# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The ZEC process adapter, driven by a stub engine.

The real zingo-cli binary is not installed here, so these tests exercise the
adapter's own behaviour against a stand-in that speaks the same interface: what
it parses, what it refuses, and what it must never report.
"""

import dataclasses
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from xzprv.acceptance import run_checks
from xzprv.engines.registry import native_engines
from xzprv.engines.zec_process import parse_balance_block, parse_transactions_output, read_history, ZecProcessEngine
from xzprv.errors import EngineError, XzprvError
from xzprv.fixtures import fixture_from_dict

UNIFIED = "u1" + "q" * 100
TESTNET_UNIFIED = "utest1" + "q" * 100
OTHER = "u1" + "p" * 100

STUB = """#!/usr/bin/env python3
import sys
args = sys.argv[1:]
import os
record = os.environ.get("XZPRV_STUB_ARGS_FILE")
if record:
    open(record, "w").write(" ".join(args))
if "--version" in args:
    print("zingo-cli 0.5.0-stub")
    sys.exit(0)
mode = "{mode}"
if mode == "fail":
    print("engine exploded", file=sys.stderr)
    sys.exit(3)
if mode == "empty":
    sys.exit(0)
if mode == "garbage":
    print("no addresses here")
    sys.exit(0)
if mode == "json":
    print('["{address}", "{other}"]')
    sys.exit(0)
print("Address: {address}")
"""


def write_stub(directory: Path, mode: str, address: str = UNIFIED) -> Path:
    path = directory / "zingo-cli"
    path.write_text(STUB.format(mode=mode, address=address, other=OTHER), encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def zec_fixture(address: str = UNIFIED, seed_ref: str = "env:XZPRV_ZEC_TEST_SEED"):
    return fixture_from_dict(
        {
            "fixture_id": "zec-process-test",
            "schema_version": 1,
            "synthetic": True,
            "asset": "ZEC",
            "unit": "zatoshi",
            "wallet": {"scenario": "restore", "seed_ref": seed_ref, "restore_height": 0},
            "expected": {
                "primary_address": address,
                "addresses": [address],
                "balance": {"total": 0, "spendable": 0, "pending": 0},
                "history": [],
                "reconciliation_rule": None,
            },
        }
    )


class TransactionsOutputTests(unittest.TestCase):
    """History parsing is anchored on the output a real run produced."""

    # Captured from the zec-online CI run against testnet.zec.rocks: a wallet
    # with nothing in it prints only this.
    CAPTURED_EMPTY = """Launching save task...

Save task shutdown successfully.
Zingo CLI quit successfully."""

    def test_the_captured_empty_output_is_no_rows(self) -> None:
        self.assertEqual(parse_transactions_output(self.CAPTURED_EMPTY), ())

    def test_an_unread_format_raises_instead_of_inventing_rows(self) -> None:
        with self.assertRaises(EngineError):
            parse_transactions_output("TransactionSummary { txid: deadbeef, value: 12 }")


class BalanceBlockTests(unittest.TestCase):
    """The balance block is parsed, and a block with no pool lines is an error."""

    SAMPLE = """[
    confirmed_ironwood_balance: 0
    unconfirmed_ironwood_balance: 0
    total_ironwood_balance: 0

    confirmed_orchard_balance: 1_500_000
    unconfirmed_orchard_balance: 250_000
    total_orchard_balance: 1_750_000

    confirmed_transparent_balance: 12
    unconfirmed_transparent_balance: 0
    total_transparent_balance: 12
]"""

    def test_pools_are_summed_into_the_three_numbers(self) -> None:
        balance = parse_balance_block(self.SAMPLE)
        self.assertEqual(balance.spendable, 1_500_012)
        self.assertEqual(balance.pending, 250_000)
        self.assertEqual(balance.total, 1_750_012)

    def test_a_block_without_pool_lines_is_an_error_not_a_zero(self) -> None:
        with self.assertRaises(EngineError):
            parse_balance_block("Creating a new wallet\nZingo CLI quit successfully.")


class AvailabilityTests(unittest.TestCase):
    def test_missing_binary_reports_unavailable(self) -> None:
        engine = ZecProcessEngine(binary="/nonexistent/zingo-cli")
        usable, reason = engine.available()
        self.assertFalse(usable)
        self.assertIn("zingo-cli", reason)

    def test_stub_binary_reports_available(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZecProcessEngine(binary=write_stub(Path(tmp), "plain"))
            usable, reason = engine.available()
            self.assertTrue(usable, reason)
            self.assertIn("0.5.0-stub", reason)


class RecoveryTests(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["XZPRV_ZEC_TEST_SEED"] = "test seed words only"
        self.addCleanup(os.environ.pop, "XZPRV_ZEC_TEST_SEED", None)

    def test_plain_output_yields_the_address(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZecProcessEngine(binary=write_stub(Path(tmp), "plain"))
            snapshot = engine.recover(zec_fixture())
        self.assertEqual(snapshot.primary_address, UNIFIED)
        self.assertEqual(snapshot.asset.value, "ZEC")

    def test_json_output_yields_the_addresses(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZecProcessEngine(binary=write_stub(Path(tmp), "json"))
            snapshot = engine.recover(zec_fixture())
        self.assertEqual(snapshot.primary_address, UNIFIED)
        self.assertIn(OTHER, snapshot.addresses)

    def test_no_address_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZecProcessEngine(binary=write_stub(Path(tmp), "garbage"))
            with self.assertRaises(XzprvError):
                engine.recover(zec_fixture())

    def test_empty_output_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZecProcessEngine(binary=write_stub(Path(tmp), "empty"))
            with self.assertRaises(XzprvError):
                engine.recover(zec_fixture())

    def test_a_failing_engine_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZecProcessEngine(binary=write_stub(Path(tmp), "fail"))
            with self.assertRaises(XzprvError):
                engine.recover(zec_fixture())

    def test_a_fixture_with_an_inline_seed_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZecProcessEngine(binary=write_stub(Path(tmp), "plain"))
            with self.assertRaises(XzprvError):
                engine.recover(zec_fixture(seed_ref="literal:some words"))

    def test_a_missing_environment_seed_is_refused(self) -> None:
        os.environ.pop("XZPRV_ZEC_TEST_SEED", None)
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZecProcessEngine(binary=write_stub(Path(tmp), "plain"))
            with self.assertRaises(XzprvError):
                engine.recover(zec_fixture())

    def test_the_snapshot_carries_no_balance_it_did_not_read(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZecProcessEngine(binary=write_stub(Path(tmp), "plain"))
            snapshot = engine.recover(zec_fixture())
        self.assertEqual(snapshot.balance.total, 0)
        self.assertTrue(any("no indexer" in note for note in snapshot.notes))


class HarnessIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["XZPRV_ZEC_TEST_SEED"] = "test seed words only"
        self.addCleanup(os.environ.pop, "XZPRV_ZEC_TEST_SEED", None)

    def test_the_harness_accepts_the_recovered_address(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZecProcessEngine(binary=write_stub(Path(tmp), "plain"))
            fixture = zec_fixture()
            checks = {c.name: c.ok for c in run_checks(fixture, engine.recover(fixture))}
        self.assertTrue(checks["primary_address_recovered"])
        self.assertTrue(checks["address_set_matches"])

    def test_the_harness_rejects_the_wrong_address(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZecProcessEngine(binary=write_stub(Path(tmp), "plain"))
            wrong = zec_fixture(address=OTHER)
            checks = {c.name: c.ok for c in run_checks(wrong, engine.recover(wrong))}
        self.assertFalse(checks["primary_address_recovered"])
        self.assertFalse(checks["address_set_matches"])


class TestnetChainTests(unittest.TestCase):
    """The regression tests for a defect the real binary found.

    The adapter defaults to --chain testnet, where zingo-cli prints utest1
    addresses. The pattern it used to accept only mainnet forms, so
    `python3 -m xzprv acceptance` failed with "printed no address this adapter
    recognises" while the engine was working. Both tests below would have
    caught it before the binary ever ran.
    """

    def setUp(self) -> None:
        os.environ["XZPRV_ZEC_TEST_SEED"] = "test seed words only"
        self.addCleanup(os.environ.pop, "XZPRV_ZEC_TEST_SEED", None)

    def test_a_testnet_unified_address_is_recognised(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZecProcessEngine(binary=write_stub(Path(tmp), "plain", TESTNET_UNIFIED))
            self.assertEqual(engine.chain, "testnet")
            snapshot = engine.recover(zec_fixture(address=TESTNET_UNIFIED))
        self.assertEqual(snapshot.primary_address, TESTNET_UNIFIED)

    def test_the_harness_accepts_a_testnet_address_from_the_registry_engine(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stub = write_stub(Path(tmp), "plain", TESTNET_UNIFIED)
            with mock.patch.dict(os.environ, {"XZPRV_ZINGO_BIN": str(stub)}):
                engine = next(e for e in native_engines() if isinstance(e, ZecProcessEngine))
                self.assertTrue(engine.available()[0])
                fixture = zec_fixture(address=TESTNET_UNIFIED)
                checks = {c.name: c.ok for c in run_checks(fixture, engine.recover(fixture))}
        self.assertTrue(checks["primary_address_recovered"])
        self.assertTrue(checks["address_set_matches"])


class ConfiguredBinaryTests(unittest.TestCase):
    """XZPRV_ZINGO_BIN was named in the error message but never read."""

    def setUp(self) -> None:
        os.environ["XZPRV_ZEC_TEST_SEED"] = "test seed words only"
        self.addCleanup(os.environ.pop, "XZPRV_ZEC_TEST_SEED", None)

    def test_the_environment_variable_points_the_engine_at_the_binary(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stub = write_stub(Path(tmp), "plain")
            with mock.patch.dict(os.environ, {"XZPRV_ZINGO_BIN": str(stub)}):
                engine = ZecProcessEngine()
                available, detail = engine.available()
                self.assertTrue(available, detail)
                snapshot = engine.recover(zec_fixture())
        self.assertEqual(snapshot.primary_address, UNIFIED)

    def test_a_configured_path_that_is_not_a_file_reports_unavailable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"XZPRV_ZINGO_BIN": str(Path(tmp) / "missing")}):
                available, detail = ZecProcessEngine().available()
        self.assertFalse(available)
        self.assertIn("not found", detail)



class ChainConfigurationTests(unittest.TestCase):
    """The chain is configuration: an argument, the environment, or the fixture."""

    def setUp(self) -> None:
        os.environ["XZPRV_ZEC_TEST_SEED"] = "test seed words only"
        self.addCleanup(os.environ.pop, "XZPRV_ZEC_TEST_SEED", None)
        for name in ("XZPRV_ZEC_CHAIN", "XZPRV_STUB_ARGS_FILE"):
            os.environ.pop(name, None)

    def test_the_default_chain_is_testnet(self) -> None:
        self.assertEqual(ZecProcessEngine().chain, "testnet")

    def test_the_environment_can_select_the_chain(self) -> None:
        with mock.patch.dict(os.environ, {"XZPRV_ZEC_CHAIN": "mainnet"}):
            self.assertEqual(ZecProcessEngine().chain, "mainnet")

    def test_an_explicit_argument_wins_over_the_environment(self) -> None:
        with mock.patch.dict(os.environ, {"XZPRV_ZEC_CHAIN": "mainnet"}):
            self.assertEqual(ZecProcessEngine(chain="testnet").chain, "testnet")

    def test_a_fixture_can_name_its_own_chain(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stub = write_stub(Path(tmp), "plain")
            record = Path(tmp) / "args.txt"
            fixture = dataclasses.replace(zec_fixture(), wallet=dict(zec_fixture().wallet, chain="mainnet"))
            with mock.patch.dict(os.environ, {"XZPRV_STUB_ARGS_FILE": str(record)}):
                engine = ZecProcessEngine(binary=stub, chain="testnet")
                engine.recover(fixture)
            self.assertIn("--chain mainnet", record.read_text(encoding="utf-8"))


class TestVectorOnlyTests(unittest.TestCase):
    """The seed is on the command line, so only test vectors are accepted."""

    def test_a_seed_variable_without_test_in_its_name_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZecProcessEngine(binary=write_stub(Path(tmp), "plain"))
            fixture = zec_fixture(seed_ref="env:XZPRV_ZEC_SEED")
            with mock.patch.dict(os.environ, {"XZPRV_ZEC_SEED": "a seed worth stealing"}):
                with self.assertRaises(XzprvError) as caught:
                    engine.recover(fixture)
        self.assertIn("test vectors only", str(caught.exception))
        self.assertIn("XZPRV_ZEC_SEED", str(caught.exception))

    def test_a_variable_named_as_a_test_seed_is_accepted(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            engine = ZecProcessEngine(binary=write_stub(Path(tmp), "plain"))
            fixture = zec_fixture(seed_ref="env:XZPRV_ZEC_TEST_SEED")
            with mock.patch.dict(os.environ, {"XZPRV_ZEC_TEST_SEED": "public test vector words"}):
                snapshot = engine.recover(fixture)
        self.assertEqual(snapshot.primary_address, UNIFIED)


if __name__ == "__main__":
    unittest.main()


class HistoryBoundaryTests(unittest.TestCase):
    """An unread history format is a stated limitation, never a crash."""

    def test_an_unknown_format_gives_a_stated_limitation_and_no_rows(self) -> None:
        rows, state = read_history("TransactionSummary { txid: deadbeef, value: 12 }")
        self.assertEqual(rows, ())
        self.assertNotEqual(state, "read")
        self.assertIn("not supported", state)

    def test_the_captured_empty_output_is_read_normally(self) -> None:
        rows, state = read_history(TransactionsOutputTests.CAPTURED_EMPTY)
        self.assertEqual(rows, ())
        self.assertEqual(state, "read")
