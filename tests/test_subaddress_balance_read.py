# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""A per-subaddress balance read that fails is a failure, not a zero.

The snapshot carries one balance per address, and the acceptance check compares
the restore against it. A subaddress the engine omits from the account-wide list
is asked for directly; that read used to be wrapped in ``except Exception`` that
wrote ``(0, 0)``, so a failed read became a balance of zero and the comparison
was made against a number the engine never reported.
"""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path

from xzprv.engines.xmr_rpc import MoneroWalletRpcEngine
from xzprv.fixtures import fixture_from_dict

SEED_ENV = "XZPRV_TEST_SEED_FOR_BALANCE_READ"


def a_fixture():
    return fixture_from_dict(
        {
            "fixture_id": "quiet-subaddress",
            "schema_version": 1,
            "synthetic": True,
            "asset": "XMR",
            "unit": "piconero",
            "wallet": {
                "scenario": "test",
                "seed_ref": f"env:{SEED_ENV}",
                "restore_height": 0,
            },
            "expected": {
                "primary_address": "addr-0",
                "addresses": ["addr-0", "addr-1"],
                "balance": {"total": 0, "spendable": 0, "pending": 0},
                "history": [],
                "reconciliation_rule": None,
            },
        }
    )


class QuietSubaddressTests(unittest.TestCase):
    def setUp(self) -> None:
        self._saved = os.environ.get(SEED_ENV)
        os.environ[SEED_ENV] = "test seed that is never sent anywhere"
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        if self._saved is None:
            self.addCleanup(os.environ.pop, SEED_ENV, None)
        else:
            self.addCleanup(os.environ.__setitem__, SEED_ENV, self._saved)

    def engine(self, on_index_read):
        engine = MoneroWalletRpcEngine(port=1, timeout=1.0, wallet_dir=Path(self._dir.name))
        engine.available = lambda: (True, "")

        def fake_call(method, params=None, timeout=None):
            params = dict(params or {})
            if method == "restore_deterministic_wallet":
                return {}
            if method == "refresh":
                return {}
            if method == "get_height":
                return {"height": 1}
            if method == "get_address":
                if params:
                    return {
                        "addresses": [
                            {"address": "addr-0", "address_index": 0},
                            {"address": "addr-1", "address_index": 1},
                        ]
                    }
                return {"address": "addr-0"}
            if method == "get_balance":
                if "address_index" in params:
                    return on_index_read(params["address_index"][0])
                # The account-wide read lists nothing: both subaddresses are quiet.
                return {"balance": 0, "unlocked_balance": 0, "per_subaddress": []}
            if method == "get_transfers":
                return {}
            if method == "get_version":
                return {"version": "0.18.5.5"}
            return {}

        engine._call = fake_call
        return engine

    def test_a_failed_per_address_read_propagates(self) -> None:
        def on_index_read(index):
            raise RuntimeError(f"get_balance for address index {index} failed")

        with self.assertRaises(RuntimeError):
            self.engine(on_index_read).recover(a_fixture())

    def test_a_read_that_answers_still_gives_that_address_its_balance(self) -> None:
        def on_index_read(index):
            return {"per_subaddress": [{"balance": 100 + index, "unlocked_balance": 100 + index}]}

        snapshot = self.engine(on_index_read).recover(a_fixture())
        by_address = {row.address: row.balance.total for row in snapshot.address_balances}
        self.assertEqual(by_address, {"addr-0": 100, "addr-1": 101})

    def test_no_zero_is_written_for_an_address_whose_read_failed(self) -> None:
        # The guard that was removed: a failure must not leave a (0, 0) row behind.
        seen = []

        def on_index_read(index):
            seen.append(index)
            raise RuntimeError("boom")

        with self.assertRaises(RuntimeError):
            self.engine(on_index_read).recover(a_fixture())
        self.assertEqual(seen, [0], "the first failed read stops the snapshot")


if __name__ == "__main__":
    unittest.main()
