# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

import json
import tempfile
import unittest
from pathlib import Path

from xzprv.errors import FixtureError
from xzprv.fixtures import load_fixture, load_fixtures
from xzprv.models import Asset

FIXTURE_DIR = Path(__file__).parent / "fixtures"


class RestoreHeightTests(unittest.TestCase):
    """A restore height is a block number or it is nothing.

    ``True`` is an ``int`` in Python, so a fixture carrying
    ``"restore_height": true`` was accepted and restored from block 1: a silent
    full-chain rescan instead of a refusal.
    """

    def _fixture_with(self, value):
        from xzprv.fixtures import fixture_from_dict

        payload = json.loads((FIXTURE_DIR / "xmr-synthetic-0001.json").read_text(encoding="utf-8"))
        payload["wallet"]["restore_height"] = value
        return fixture_from_dict(payload)

    def test_a_bool_is_refused(self):
        for value in (True, False):
            with self.subTest(value=value), self.assertRaises(FixtureError):
                self._fixture_with(value)

    def test_a_negative_or_text_height_is_refused(self):
        for value in (-1, "3100000", 1.5):
            with self.subTest(value=value), self.assertRaises(FixtureError):
                self._fixture_with(value)

    def test_a_real_height_is_kept(self):
        self.assertEqual(self._fixture_with(3100000).restore_height, 3100000)

    def test_an_absent_height_is_none(self):
        self.assertIsNone(self._fixture_with(None).restore_height)


class LoadFixtureTests(unittest.TestCase):
    def test_loads_the_synthetic_fixture(self):
        fixtures = load_fixtures(FIXTURE_DIR)
        self.assertEqual([f.asset for f in fixtures], [Asset.XMR])
        self.assertTrue(all(f.synthetic for f in fixtures))

    def test_reads_the_declared_expectations(self):
        fixture = load_fixture(FIXTURE_DIR / "xmr-synthetic-0001.json")
        self.assertEqual(fixture.expected.primary_address, "SYNTH-XMR-PRIMARY-0001")
        self.assertEqual(fixture.expected.balance.total, 2500000000000)
        self.assertEqual(sum(1 for row in fixture.expected.history if row.is_change), 1)
        self.assertEqual(fixture.restore_height, 3100000)

    def _write(self, payload):
        handle = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(payload, handle)
        handle.close()
        return Path(handle.name)

    def _base(self):
        return {
            "fixture_id": "x",
            "schema_version": 1,
            "synthetic": True,
            "asset": "XMR",
            "wallet": {"seed_ref": "synthetic-seed"},
            "expected": {
                "primary_address": "A",
                "addresses": ["A"],
                "balance": {"total": 0, "spendable": 0, "pending": 0},
                "history": [],
            },
        }

    def test_rejects_a_non_synthetic_fixture(self):
        payload = self._base()
        payload["synthetic"] = False
        with self.assertRaises(FixtureError):
            load_fixture(self._write(payload))

    def test_rejects_secret_material(self):
        payload = self._base()
        payload["wallet"]["mnemonic"] = "one two three"
        with self.assertRaises(FixtureError):
            load_fixture(self._write(payload))

    def test_rejects_secret_material_nested_anywhere(self):
        payload = self._base()
        payload["expected"]["history"] = [
            {"txid": "t", "direction": "in", "amount": 1, "confirmations": 0, "private_key": "x"}
        ]
        with self.assertRaises(FixtureError):
            load_fixture(self._write(payload))

    def test_rejects_an_unknown_schema_version(self):
        payload = self._base()
        payload["schema_version"] = 99
        with self.assertRaises(FixtureError):
            load_fixture(self._write(payload))

    def test_rejects_an_unknown_top_level_key(self):
        payload = self._base()
        payload["seed_words"] = ["a"]
        with self.assertRaises(FixtureError):
            load_fixture(self._write(payload))

    def test_rejects_a_balance_that_does_not_add_up(self):
        payload = self._base()
        payload["expected"]["balance"] = {"total": 10, "spendable": 4, "pending": 4}
        with self.assertRaises(FixtureError):
            load_fixture(self._write(payload))


if __name__ == "__main__":
    unittest.main()
