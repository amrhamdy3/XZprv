# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

import unittest
from pathlib import Path

from xzprv.engines.mock import MockRecoveryEngine
from xzprv.errors import EngineError
from xzprv.fixtures import load_fixture
from xzprv.models import Asset, EngineKind

FIXTURE_DIR = Path(__file__).parent / "fixtures"


class MockEngineTests(unittest.TestCase):
    def setUp(self):
        self.xmr = load_fixture(FIXTURE_DIR / "xmr-synthetic-0001.json")
        self.zec = load_fixture(FIXTURE_DIR / "zec-synthetic-0001.json")

    def test_mock_is_labelled_and_available(self):
        engine = MockRecoveryEngine(Asset.XMR)
        self.assertIs(engine.kind, EngineKind.MOCK)
        usable, reason = engine.available()
        self.assertTrue(usable)
        self.assertIn("synthetic", reason)

    def test_mock_never_claims_signing(self):
        capabilities = MockRecoveryEngine(Asset.ZEC).capabilities()
        self.assertFalse(capabilities["sign"])
        self.assertFalse(capabilities["chain_scan"])
        self.assertFalse(capabilities["address_derivation"])

    def test_snapshot_is_marked_synthetic(self):
        snapshot = MockRecoveryEngine(Asset.XMR).recover(self.xmr)
        self.assertTrue(snapshot.synthetic)
        self.assertIs(snapshot.engine_kind, EngineKind.MOCK)
        self.assertEqual(snapshot.primary_address, self.xmr.expected.primary_address)
        self.assertEqual(snapshot.restore_height, 3100000)
        self.assertTrue(any("not derived from a seed" in note for note in snapshot.notes))

    def test_refuses_a_fixture_for_the_other_asset(self):
        with self.assertRaises(EngineError):
            MockRecoveryEngine(Asset.XMR).recover(self.zec)


if __name__ == "__main__":
    unittest.main()
