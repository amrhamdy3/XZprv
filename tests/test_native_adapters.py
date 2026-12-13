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
from xzprv.engines.zec_native import LibrustzcashEngine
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

    def test_adapter_declares_no_signing_or_broadcast(self):
        capabilities = MoneroWalletRpcEngine().capabilities()
        self.assertFalse(capabilities["sign"])
        self.assertFalse(capabilities["broadcast"])


class ZecAdapterTests(unittest.TestCase):
    def test_zec_engine_reports_no_binding(self):
        engine = LibrustzcashEngine()
        usable, reason = engine.available()
        self.assertFalse(usable)
        self.assertIn("librustzcash", reason)

    def test_zec_recover_raises_rather_than_faking_data(self):
        with self.assertRaises(EngineUnavailable):
            LibrustzcashEngine().recover(load_fixture(FIXTURE_DIR / "zec-synthetic-0001.json"))

    def test_zec_acceptance_reports_unavailable(self):
        report = run_acceptance(
            LibrustzcashEngine(), load_fixture(FIXTURE_DIR / "zec-synthetic-0001.json")
        )
        self.assertEqual(report.status, UNAVAILABLE)

    def test_native_engines_declare_no_signing(self):
        for engine in native_engines():
            capabilities = engine.capabilities()
            self.assertFalse(capabilities["sign"], engine.engine_id)
            self.assertFalse(capabilities["broadcast"], engine.engine_id)


if __name__ == "__main__":
    unittest.main()
