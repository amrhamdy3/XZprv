# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The restore attestation: what a wallet held, signed, checked by someone else.

The property this file holds: a verifier with the attestation, the signer's public
key and a chain can check the statement without the container or the wallet, and
every way the document can be wrong fails the check named for it. The tests also
hold the limit: the one scheme this build implements is Ed25519, and a research
scheme is refused with the seam's own reason rather than signed anyway.
"""

import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

from xzprv import attestation, restorecheck
from xzprv.backup import claim as claim_module
from xzprv.backup import cli as backup_cli
from xzprv.backup import container as container_module
from xzprv.backup import hybrid
from xzprv.backup import keys as key_file
from xzprv.backup.errors import BackupUnavailable

try:
    attestation.ed25519_library()
    _ED25519 = True
except attestation.AttestationUnavailable:  # pragma: no cover - a checkout without the extra
    _ED25519 = False

try:
    hybrid.libraries()
    _BACKUP_LIBRARIES = True
except BackupUnavailable:  # pragma: no cover - a checkout without the backup extra
    _BACKUP_LIBRARIES = False

NEEDS_EXTRA = "needs the backup extra: python3 -m pip install 'xzprv[backup]'"

TX1 = "1" * 64
TX2 = "2" * 64
TX3 = "3" * 64
ANCHOR_HASH = "a" * 64
BLOCK60 = "b" * 64
BLOCK70 = "c" * 64

SECRET = bytes(range(32))


def a_claim(**overrides) -> claim_module.Claim:
    data = {
        "schema": claim_module.SCHEMA,
        "network": "testnet",
        "software": "xzprv (test)",
        "anchor": {"height": 75, "hash": ANCHOR_HASH},
        "sealed_at": "2026-12-25T21:00:00Z",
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
        "network": "testnet",
        "blocks": {
            "60": {"hash": BLOCK60, "txids": [TX1]},
            "70": {"hash": BLOCK70, "txids": [TX2]},
            "75": {"hash": ANCHOR_HASH, "txids": [TX3]},
        },
    }
    data.update(overrides)
    return restorecheck.RecordedChain.from_dict(data)


class KeyFileTests(unittest.TestCase):
    def test_a_key_file_round_trips(self):
        encoded = attestation.encode_key(SECRET, public=False)
        self.assertEqual(len(encoded), attestation.KEY_FILE_LENGTH)
        self.assertEqual(attestation.decode_key(encoded, public=False), SECRET)

    def test_a_public_key_file_is_a_different_kind(self):
        encoded = attestation.encode_key(SECRET, public=True)
        self.assertEqual(attestation.decode_key(encoded, public=True), SECRET)
        with self.assertRaises(attestation.AttestationError):
            attestation.decode_key(encoded, public=False)

    def test_a_secret_key_file_is_not_read_as_a_public_one(self):
        with self.assertRaises(attestation.AttestationError):
            attestation.decode_key(attestation.encode_key(SECRET, public=False), public=True)

    def test_a_file_that_is_not_a_key_file_is_refused(self):
        with self.assertRaises(attestation.AttestationError):
            attestation.decode_key(b"x" * attestation.KEY_FILE_LENGTH)

    def test_a_wrong_length_is_refused(self):
        with self.assertRaises(attestation.AttestationError):
            attestation.decode_key(attestation.encode_key(SECRET, public=False)[:-1])

    def test_an_unknown_version_is_refused_with_its_number(self):
        encoded = bytearray(attestation.encode_key(SECRET, public=False))
        encoded[len(attestation.KEY_MAGIC)] = 9
        with self.assertRaises(attestation.AttestationError) as raised:
            attestation.decode_key(bytes(encoded))
        self.assertIn("9", str(raised.exception))

    def test_a_key_that_is_not_32_bytes_is_refused(self):
        with self.assertRaises(attestation.AttestationError):
            attestation.encode_key(b"short", public=False)


@unittest.skipUnless(_ED25519, NEEDS_EXTRA)
class AttestTests(unittest.TestCase):
    def setUp(self) -> None:
        self.secret = SECRET
        self.public = attestation.public_key_of(self.secret)

    def attest(self, claim=None, scheme_id="ed25519") -> dict:
        return attestation.attest(
            claim or a_claim(),
            self.secret,
            software="xzprv (test)",
            created_at="2026-12-25T21:10:00Z",
            scheme_id=scheme_id,
        )

    def test_the_document_names_the_scheme_the_key_and_the_digest(self):
        document = self.attest()
        self.assertEqual(document["schema"], attestation.SCHEMA)
        self.assertEqual(document["scheme"], "ed25519")
        self.assertEqual(document["public_key"], self.public.hex())
        self.assertEqual(document["claim_digest"], attestation.claim_digest(a_claim()))

    def test_the_signature_is_over_the_document_without_it(self):
        document = self.attest()
        message = attestation.canonical_bytes(document)
        signature = bytes.fromhex(document["signature"])
        self.assertTrue(attestation.Ed25519Scheme().verify(message, signature, self.public))
        # And it is not over the document with the signature in it.
        with_signature = json.dumps(document, sort_keys=True, separators=(",", ":")).encode()
        self.assertFalse(attestation.Ed25519Scheme().verify(with_signature, signature, self.public))

    def test_the_canonical_bytes_do_not_change_with_key_order(self):
        document = self.attest()
        shuffled = {key: document[key] for key in reversed(list(document))}
        self.assertEqual(attestation.canonical_bytes(document), attestation.canonical_bytes(shuffled))

    def test_the_summary_is_the_claim(self):
        claim = a_claim()
        summary = attestation.summary_of(claim)
        self.assertEqual(summary["total_piconero"], 800)
        self.assertEqual(len(summary["addresses"]), 2)
        self.assertEqual(len(summary["receipts"]), 2)
        self.assertEqual(summary["anchor"], {"height": 75, "hash": ANCHOR_HASH})

    def test_attesting_something_that_is_not_a_claim_is_refused(self):
        with self.assertRaises(attestation.AttestationError):
            attestation.attest({"not": "a claim"}, self.secret, software="x", created_at="y")

    def test_a_research_scheme_is_refused_with_the_seams_reason(self):
        with self.assertRaises(attestation.AttestationError) as raised:
            self.attest(scheme_id="ml-dsa-65")
        message = str(raised.exception)
        self.assertIn("research-only", message)
        self.assertIn("research-lab/issues/167", message)

    def test_an_unknown_scheme_is_refused_with_the_names_this_build_knows(self):
        with self.assertRaises(attestation.AttestationError) as raised:
            self.attest(scheme_id="dilithium-9")
        self.assertIn("ed25519", str(raised.exception))

    def test_a_missing_library_is_a_refusal_not_a_crash(self):
        with mock.patch.dict(sys.modules, {"cryptography.exceptions": None}):
            with self.assertRaises(attestation.AttestationUnavailable):
                attestation.ed25519_library()


@unittest.skipUnless(_ED25519, NEEDS_EXTRA)
class VerifyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.secret = SECRET
        self.public = attestation.public_key_of(self.secret)
        self.other = attestation.public_key_of(bytes(range(1, 33)))
        self.claim = a_claim()
        self.document = attestation.attest(
            self.claim, self.secret, software="xzprv (test)", created_at="2026-12-25T21:10:00Z"
        )

    def verify(self, document=None, **kwargs) -> attestation.Report:
        return attestation.verify(
            document if document is not None else self.document,
            expect_public_key=kwargs.pop("expect_public_key", self.public),
            claim=kwargs.pop("claim", self.claim),
            chain=kwargs.pop("chain", a_chain()),
            **kwargs,
        )

    def assert_fails(self, report, name) -> None:
        self.assertEqual(report.status, attestation.FAIL, report.as_dict())
        self.assertIn(name, report.failed, report.as_dict())

    def test_a_good_attestation_passes_every_check(self):
        report = self.verify()
        self.assertEqual(report.status, attestation.PASS, report.as_dict())
        self.assertEqual(report.failed, [])
        self.assertEqual(len(report.checks), len(attestation.CHECK_MEANINGS))

    def test_every_check_has_a_sentence_and_every_sentence_a_check(self):
        report = self.verify()
        self.assertEqual({check.name for check in report.checks}, set(attestation.CHECK_MEANINGS))
        for name, meaning in attestation.CHECK_MEANINGS.items():
            self.assertGreater(len(meaning), 20, f"{name} has no sentence saying what it proves")

    def test_a_changed_byte_in_the_signature_fails(self):
        document = dict(self.document)
        signature = bytearray.fromhex(document["signature"])
        signature[0] ^= 0x01
        document["signature"] = bytes(signature).hex()
        self.assert_fails(self.verify(document=document), "signature_verifies")

    def test_a_changed_anchor_fails_the_signature(self):
        document = dict(self.document)
        document["anchor"] = {"height": 75, "hash": "d" * 64}
        self.assert_fails(self.verify(document=document), "signature_verifies")

    def test_a_changed_amount_fails_the_signature(self):
        document = json.loads(json.dumps(self.document))
        document["receipts"][0]["amount_piconero"] = 501
        self.assert_fails(self.verify(document=document), "signature_verifies")

    def test_a_document_signed_by_another_key_fails_the_expected_key_check(self):
        self.assert_fails(self.verify(expect_public_key=self.other), "public_key_is_the_expected_one")

    def test_a_claim_that_is_not_the_one_attested_fails_the_digest(self):
        other = a_claim(sealed_at="2026-12-25T21:30:00Z")
        self.assert_fails(self.verify(claim=other), "claim_digest_matches")

    def test_a_summary_that_differs_from_the_claim_fails(self):
        # Signed by the same key over a different summary: the signature is good,
        # and the claim it names is not the claim handed to the verifier.
        document = json.loads(json.dumps(self.document))
        document["receipts"] = document["receipts"][:1]
        document.pop("signature")
        signature = attestation.Ed25519Scheme().sign(
            attestation.canonical_bytes(document), self.secret
        )
        document["signature"] = signature.hex()
        report = self.verify(document=document)
        self.assert_fails(report, "claim_summary_matches")

    def test_a_chain_that_shows_another_hash_fails_the_anchor(self):
        chain = a_chain(blocks={
            "60": {"hash": BLOCK60, "txids": [TX1]},
            "70": {"hash": BLOCK70, "txids": [TX2]},
            "75": {"hash": "d" * 64, "txids": [TX3]},
        })
        self.assert_fails(self.verify(chain=chain), "anchor_hash_matches")

    def test_a_chain_that_does_not_show_the_anchor_height_fails(self):
        chain = a_chain(blocks={"60": {"hash": BLOCK60, "txids": [TX1]}})
        self.assert_fails(self.verify(chain=chain), "anchor_block_is_on_chain")

    def test_a_receipt_that_is_not_in_the_block_at_its_height_fails(self):
        chain = a_chain(blocks={
            "60": {"hash": BLOCK60, "txids": [TX3]},
            "70": {"hash": BLOCK70, "txids": [TX2]},
            "75": {"hash": ANCHOR_HASH, "txids": [TX3]},
        })
        self.assert_fails(self.verify(chain=chain), "receipts_are_anchored")

    def test_a_document_that_is_not_an_attestation_is_refused_before_anything_else(self):
        report = self.verify(document={"schema": "something-else"})
        self.assert_fails(report, "attestation_well_formed")
        self.assertEqual([check.name for check in report.checks], ["attestation_well_formed"])

    def test_a_research_scheme_in_the_document_is_refused_with_the_seams_reason(self):
        document = json.loads(json.dumps(self.document))
        document["scheme"] = "sphincs+"
        report = self.verify(document=document)
        self.assert_fails(report, "scheme_is_implemented_here")
        self.assertIn("research-only", report.checks[1].detail)

    def test_without_a_chain_the_anchoring_checks_are_not_run_and_the_report_says_so(self):
        report = self.verify(chain=None)
        self.assertNotIn("anchor_hash_matches", [check.name for check in report.checks])
        self.assertTrue(any("no chain was supplied" in note for note in report.notes))

    def test_without_a_claim_the_digest_checks_are_not_run_and_the_report_says_so(self):
        report = self.verify(claim=None)
        self.assertNotIn("claim_digest_matches", [check.name for check in report.checks])
        self.assertTrue(any("no claim was supplied" in note for note in report.notes))

    def test_without_an_expected_key_the_report_says_the_signer_was_not_pinned(self):
        report = self.verify(expect_public_key=None)
        self.assertNotIn("public_key_is_the_expected_one", [check.name for check in report.checks])
        self.assertTrue(any("no expected public key" in note for note in report.notes))

    def test_the_report_always_says_the_signature_is_ed25519(self):
        report = self.verify()
        self.assertTrue(any("Ed25519" in note for note in report.notes))

    def test_a_chain_on_another_network_is_refused_rather_than_used(self):
        chain = a_chain(network="stagenet")
        report = self.verify(chain=chain)
        self.assertEqual(report.status, attestation.FAIL)
        self.assertEqual(report.failed, ["anchor_block_is_on_chain"])
        self.assertIn("nothing is compared across networks", report.checks[-1].detail)
        self.assertNotIn("anchor_hash_matches", [check.name for check in report.checks])
        self.assertNotIn("receipts_are_anchored", [check.name for check in report.checks])
        self.assertTrue(any("belongs to another network" in note for note in report.notes))


@unittest.skipUnless(_ED25519, NEEDS_EXTRA)
class ReviewFindingTests(unittest.TestCase):
    """One test per finding the Graphify review made on PR #48, so a fix stays fixed."""

    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)

    def tearDown(self) -> None:
        self.directory.cleanup()

    def test_a_secret_key_is_never_written_over_an_existing_file(self):
        target = self.root / "s.key"
        target.write_bytes(b"an older key that signed real attestations")
        with self.assertRaises(attestation.AttestationError):
            attestation.write_secret_key(target, bytes(range(32)))
        self.assertEqual(target.read_bytes(), b"an older key that signed real attestations")

    def test_a_new_secret_key_file_is_owner_only_and_the_mode_is_not_a_later_step(self):
        target = self.root / "s.key"
        attestation.write_secret_key(target, bytes(range(32)))
        self.assertEqual(target.stat().st_mode & 0o777, 0o600)

    def test_an_unavailable_scheme_fails_the_check_instead_of_raising(self):
        document = attestation.attest(
            a_claim(), bytes(range(32)), software="test", created_at="2026-12-25T00:00:00Z"
        )
        with mock.patch.object(
            attestation.Ed25519Scheme,
            "verify",
            side_effect=attestation.AttestationUnavailable("the cryptography library is not installed"),
        ):
            report = attestation.verify(document)
        self.assertEqual(report.status, attestation.FAIL)
        self.assertEqual(report.failed, ["signature_verifies"])
        self.assertIn("not installed", report.checks[-1].detail)
        self.assertTrue(any("unavailable in this environment" in note for note in report.notes))

    def test_a_receipt_that_is_not_a_receipt_is_refused_rather_than_crashing(self):
        document = attestation.attest(
            a_claim(), bytes(range(32)), software="test", created_at="2026-12-25T00:00:00Z"
        )
        document["receipts"] = [{"txid": TX1, "index": 0, "height": "not a number",
                                 "amount_piconero": 1, "amount_source": "visible-on-chain"}]
        report = attestation.verify(document)
        self.assertEqual(report.status, attestation.FAIL)
        self.assertEqual(report.failed, ["attestation_well_formed"])
        self.assertIn("height", report.checks[-1].detail)

    def test_an_address_that_is_not_an_address_is_refused_rather_than_passing(self):
        document = attestation.attest(
            a_claim(), bytes(range(32)), software="test", created_at="2026-12-25T00:00:00Z"
        )
        document["addresses"] = [{"index": 0, "address": "A0"}]
        report = attestation.verify(document)
        self.assertEqual(report.status, attestation.FAIL)
        self.assertEqual(report.failed, ["attestation_well_formed"])
        self.assertIn("total", report.checks[-1].detail)

    def test_an_attestation_file_that_is_not_json_is_a_refusal(self):
        path = self.root / "a.json"
        path.write_text("this is not json", encoding="utf-8")
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = backup_cli.main(["verify-attestation", "--attestation", str(path)])
            except SystemExit as exc:
                code = int(exc.code or 0)
        self.assertEqual(code, 1)
        self.assertIn("is not JSON", err.getvalue())


@unittest.skipUnless(_ED25519 and _BACKUP_LIBRARIES, NEEDS_EXTRA)
class AttestationCommandTests(unittest.TestCase):
    """The three commands, end to end, over a container and a recorded chain."""

    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.root = Path(self.directory.name)
        public_key, secret_key = hybrid.kem_generate()
        (self.root / "c.key").write_bytes(key_file.encode_secret_key(secret_key))
        (self.root / "wallet.xzprv").write_bytes(
            container_module.seal(
                claim_module.wrap(b"wallet bytes", a_claim()), public_key, container_module.KIND_BACKUP
            )
        )
        (self.root / "chain.json").write_text(json.dumps({
            "network": "testnet",
            "blocks": {
                "60": {"hash": BLOCK60, "txids": [TX1]},
                "70": {"hash": BLOCK70, "txids": [TX2]},
                "75": {"hash": ANCHOR_HASH, "txids": [TX3]},
            },
        }), encoding="utf-8")

    def tearDown(self) -> None:
        self.directory.cleanup()

    def run_cli(self, *args: str) -> tuple[int, str, str]:
        out, err = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                code = backup_cli.main(list(args))
            except SystemExit as exc:
                code = int(exc.code or 0)
        return code, out.getvalue(), err.getvalue()

    def make_keys(self) -> None:
        code, _, _ = self.run_cli("attest-keygen", "--out", str(self.root / "s.key"),
                                  "--public-out", str(self.root / "s.pub"))
        self.assertEqual(code, 0)

    def test_keygen_writes_an_owner_only_secret_file(self):
        self.make_keys()
        mode = os.stat(self.root / "s.key").st_mode & 0o777
        self.assertEqual(mode, 0o600)
        self.assertEqual((self.root / "s.key").stat().st_size, attestation.KEY_FILE_LENGTH)

    def test_attest_then_verify_passes(self):
        self.make_keys()
        code, out, _ = self.run_cli(
            "attest", "--container", str(self.root / "wallet.xzprv"), "--key", str(self.root / "c.key"),
            "--signing-key", str(self.root / "s.key"), "--out", str(self.root / "a.json"),
        )
        self.assertEqual(code, 0, out)
        self.assertTrue((self.root / "a.json").is_file())
        code, out, _ = self.run_cli(
            "verify-attestation", "--attestation", str(self.root / "a.json"),
            "--public-key", str(self.root / "s.pub"),
            "--container", str(self.root / "wallet.xzprv"), "--key", str(self.root / "c.key"),
            "--chain", str(self.root / "chain.json"),
        )
        self.assertEqual(code, 0, out)
        self.assertIn("attestation: pass", out)

    def test_verify_exits_non_zero_when_a_check_fails(self):
        self.make_keys()
        self.run_cli(
            "attest", "--container", str(self.root / "wallet.xzprv"), "--key", str(self.root / "c.key"),
            "--signing-key", str(self.root / "s.key"), "--out", str(self.root / "a.json"),
        )
        (self.root / "other.pub").write_bytes(
            attestation.encode_key(attestation.public_key_of(bytes(range(1, 33))), public=True)
        )
        code, out, _ = self.run_cli(
            "verify-attestation", "--attestation", str(self.root / "a.json"),
            "--public-key", str(self.root / "other.pub"),
        )
        self.assertEqual(code, 1)
        self.assertIn("public_key_is_the_expected_one", out)

    def test_a_container_without_a_key_is_a_refusal(self):
        self.make_keys()
        self.run_cli(
            "attest", "--container", str(self.root / "wallet.xzprv"), "--key", str(self.root / "c.key"),
            "--signing-key", str(self.root / "s.key"), "--out", str(self.root / "a.json"),
        )
        code, _, err = self.run_cli(
            "verify-attestation", "--attestation", str(self.root / "a.json"),
            "--container", str(self.root / "wallet.xzprv"),
        )
        self.assertEqual(code, 1)
        self.assertIn("--container needs --key", err)

    def test_attesting_a_container_that_does_not_open_is_a_refusal(self):
        self.make_keys()
        code, _, err = self.run_cli(
            "attest", "--container", str(self.root / "wallet.xzprv"), "--key", str(self.root / "s.key"),
            "--signing-key", str(self.root / "s.key"), "--out", str(self.root / "a.json"),
        )
        self.assertEqual(code, 1)
        self.assertIn("refused:", err)


if __name__ == "__main__":
    unittest.main()
