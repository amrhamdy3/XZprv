# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Guards that keep this stage offline and free of secret material."""

import json
import re
import socket
import unittest
from pathlib import Path
from unittest import mock

from xzprv import seedformats
from xzprv.acceptance import PASS, run_suite
from xzprv.engines.registry import mock_engines
from xzprv.fixtures import load_fixtures

FIXTURE_DIR = Path(__file__).parent / "fixtures"


def _blocked(*args, **kwargs):
    raise AssertionError("the acceptance harness opened a network connection")


class OfflineTests(unittest.TestCase):
    def test_mock_acceptance_makes_no_network_connection(self):
        with mock.patch.object(socket.socket, "connect", _blocked), mock.patch.object(
            socket, "create_connection", _blocked
        ):
            reports = run_suite(mock_engines(), load_fixtures(FIXTURE_DIR))
        self.assertTrue(all(report.status == PASS for report in reports))


class SecretHygieneTests(unittest.TestCase):
    def test_fixtures_contain_only_references(self):
        for fixture in load_fixtures(FIXTURE_DIR):
            self.assertIn("seed_ref", fixture.wallet, fixture.fixture_id)
            for value in fixture.wallet.values():
                self.assertNotIsInstance(value, list, fixture.fixture_id)

    def test_no_fixture_address_looks_like_a_mainnet_address(self):
        # Placeholders are prefixed so a synthetic fixture cannot be mistaken
        # for real chain data.
        for fixture in load_fixtures(FIXTURE_DIR):
            for address in fixture.expected.addresses:
                self.assertTrue(address.startswith("SYNTH-"), address)


class EvidenceHygieneTests(unittest.TestCase):
    """The evidence files are reports, and a report must not carry a secret.

    ``evidence/README.md`` says the evidence carries no seed, no key and no
    password. This is the test that keeps that true: every value under a
    secret-shaped key has to be a fingerprint, a count, a flag or a public
    address, and no value and no transcript line may be a polyseed phrase.
    """

    EVIDENCE = Path(__file__).resolve().parents[1] / "evidence"
    FINGERPRINT = re.compile(r"^[0-9a-f]{16}$")
    # A Monero address is 95 base58 characters, or 106 for an integrated one.
    # An address names a wallet; the material behind it is what must not ship.
    ADDRESS = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{95}(?:[1-9A-HJ-NP-Za-km-z]{11})?$")
    SECRET_WORDS = ("seed", "mnemonic", "passphrase", "password", "private", "secret", "key", "offset")

    def files(self):
        paths = sorted(self.EVIDENCE.glob("*.json"))
        self.assertTrue(paths, "there are no evidence files to check")
        return paths

    def leaves(self, node, path=""):
        if isinstance(node, dict):
            for key, value in node.items():
                yield from self.leaves(value, f"{path}.{key}" if path else str(key))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                yield from self.leaves(value, f"{path}[{index}]")
        else:
            yield path, node

    def test_every_secret_shaped_key_holds_a_fingerprint_a_count_a_flag_or_an_address(self):
        for path in self.files():
            data = json.loads(path.read_text(encoding="utf-8"))
            for key, value in self.leaves(data):
                leaf = key.rsplit(".", 1)[-1].split("[")[0].lower()
                if not any(word in leaf for word in self.SECRET_WORDS):
                    continue
                with self.subTest(file=path.name, key=key):
                    if value is None or value == "" or isinstance(value, (bool, int)):
                        continue
                    if isinstance(value, str) and self.FINGERPRINT.match(value):
                        continue
                    if isinstance(value, str) and self.ADDRESS.match(value):
                        continue
                    self.fail(
                        f"{path.name}:{key} carries {value!r}, which is not a fingerprint, "
                        "a count, a flag or an address"
                    )

    def test_no_value_and_no_line_is_a_polyseed_phrase(self):
        words = set(seedformats.WORDS)
        for path in self.files():
            data = json.loads(path.read_text(encoding="utf-8"))
            for key, value in self.leaves(data):
                if isinstance(value, str):
                    with self.subTest(file=path.name, key=key):
                        self.assertFalse(
                            self.looks_like_a_polyseed(value, words),
                            f"{path.name}:{key} is a polyseed phrase",
                        )
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                with self.subTest(file=path.name, line=number):
                    self.assertFalse(
                        self.looks_like_a_polyseed(line, words),
                        f"{path.name}:{number} is a polyseed phrase",
                    )

    @staticmethod
    def looks_like_a_polyseed(text, words):
        tokens = text.split()
        return len(tokens) == 16 and all(token.lower() in words for token in tokens)


if __name__ == "__main__":
    unittest.main()
