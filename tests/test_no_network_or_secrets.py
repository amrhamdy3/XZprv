# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Guards that keep this stage offline and free of secret material."""

import socket
import unittest
from pathlib import Path
from unittest import mock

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


if __name__ == "__main__":
    unittest.main()
