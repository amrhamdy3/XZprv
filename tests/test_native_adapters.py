# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Native adapters must report themselves honestly.

Nothing here needs a running wallet engine: the point is that an engine which
is unreachable, or which was never given a test seed, is reported as
unavailable, never as a passing recovery.
"""

import unittest
from pathlib import Path

from xzprv.acceptance import UNAVAILABLE, run_acceptance
from xzprv.engines.registry import native_engines
from xzprv.engines.xmr_rpc import MoneroWalletRpcEngine
from xzprv.errors import EngineError, EngineUnavailable
from xzprv.fixtures import fixture_from_dict, load_fixture

FIXTURE_DIR = Path(__file__).parent / "fixtures"


def _fixture_with_seed_ref(seed_ref: str):
    return fixture_from_dict(
        {
            "fixture_id": "xmr-seed-ref-probe",
            "schema_version": 1,
            "synthetic": True,
            "asset": "XMR",
            "unit": "piconero",
            "provenance": {"kind": "synthetic"},
            "wallet": {"scenario": "probe", "seed_ref": seed_ref},
            "expected": {
                "primary_address": "SYNTH-XMR-PRIMARY-PROBE",
                "addresses": ["SYNTH-XMR-PRIMARY-PROBE"],
                "balance": {"total": 1, "spendable": 1, "pending": 0},
                "history": [],
            },
        }
    )


class XmrRpcAdapterTests(unittest.TestCase):
    def test_refuses_a_remote_host(self):
        with self.assertRaises(EngineError):
            MoneroWalletRpcEngine(host="node.example.org")

    def test_unreachable_rpc_is_unavailable_with_a_reason(self):
        engine = MoneroWalletRpcEngine(port=1, timeout=1.0)
        usable, reason = engine.available()
        self.assertFalse(usable)
        self.assertIn("no monero-wallet-rpc reachable", reason)

    def test_fixture_seed_reference_must_be_an_environment_name(self):
        engine = MoneroWalletRpcEngine(port=1, timeout=1.0)
        fixture = _fixture_with_seed_ref("an-inline-seed-nobody-should-store")
        with self.assertRaises(EngineUnavailable) as caught:
            engine.recover(fixture)
        self.assertIn("env:", str(caught.exception))

    def test_missing_seed_variable_is_unavailable_not_a_pass(self):
        engine = MoneroWalletRpcEngine(port=1, timeout=1.0)
        fixture = _fixture_with_seed_ref("env:XZPRV_TEST_SEED_THAT_IS_NOT_SET")
        with self.assertRaises(EngineUnavailable) as caught:
            engine.recover(fixture)
        self.assertIn("XZPRV_TEST_SEED_THAT_IS_NOT_SET", str(caught.exception))

    def test_acceptance_reports_unavailable_not_pass(self):
        report = run_acceptance(
            MoneroWalletRpcEngine(port=1, timeout=1.0),
            load_fixture(FIXTURE_DIR / "xmr-synthetic-0001.json"),
        )
        self.assertEqual(report.status, UNAVAILABLE)
        self.assertEqual(report.checks, ())

    def test_adapter_declares_the_send_it_actually_has(self):
        # The adapter can receive and send, because a wallet that cannot do both
        # is not a wallet. What it still cannot do is hand out key material: the
        # engine signs inside its own process, and the boundary tests keep that so.
        capabilities = MoneroWalletRpcEngine().capabilities()
        self.assertTrue(capabilities["receive"])
        self.assertTrue(capabilities["sign"])
        self.assertTrue(capabilities["broadcast"])

    def test_native_engines_declare_receive_and_send(self):
        for engine in native_engines():
            capabilities = engine.capabilities()
            self.assertTrue(capabilities["receive"], engine.engine_id)
            self.assertTrue(capabilities["sign"], engine.engine_id)
            self.assertTrue(capabilities["broadcast"], engine.engine_id)

    def test_a_transfer_needs_a_positive_amount_and_a_destination(self):
        engine = MoneroWalletRpcEngine(port=1, timeout=0.5)
        for amount in (0, -1, True, 1.5, "1"):
            with self.subTest(amount=amount), self.assertRaises(EngineError):
                engine.transfer("5" + "A" * 94, amount)  # type: ignore[arg-type]
        with self.assertRaises(EngineError):
            engine.transfer("", 1)


if __name__ == "__main__":
    unittest.main()
