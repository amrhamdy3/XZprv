# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The fixtures that ship in the repository must obey the rules the engines enforce.

A stranger clones this repository and runs `python3 -m xzprv acceptance` first.
That command has to exit 0 on a clean checkout, with the native engines saying
"unavailable" rather than failing, so every shipped fixture must reference its
test seed through the environment and none may carry one inline.
"""

import contextlib
import io
import unittest
from pathlib import Path

from xzprv.acceptance import PASS, main, run_acceptance, run_suite
from xzprv.engines.mock import MockRecoveryEngine
from xzprv.engines.xmr_rpc import MoneroWalletRpcEngine
from xzprv.fixtures import SHIPPED_FIXTURES, load_fixtures, shipped_fixtures_dir

FIXTURE_DIR = Path(__file__).parent / "fixtures"


class ShippedFixtureTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fixtures = load_fixtures(FIXTURE_DIR)

    def test_the_shipped_set_is_not_empty(self) -> None:
        self.assertTrue(self.fixtures)

    def test_every_shipped_fixture_references_its_seed_through_the_environment(self) -> None:
        for fixture in self.fixtures:
            with self.subTest(fixture=fixture.fixture_id):
                ref = str(fixture.wallet.get("seed_ref", ""))
                self.assertTrue(ref.startswith("env:"), f"{fixture.fixture_id}: {ref!r} is not an env: reference")
                self.assertTrue(ref[len("env:") :].strip(), f"{fixture.fixture_id}: env: reference names nothing")

    def test_every_shipped_fixture_passes_the_harness_against_its_mock_engine(self) -> None:
        for fixture in self.fixtures:
            with self.subTest(fixture=fixture.fixture_id):
                report = run_acceptance(MockRecoveryEngine(fixture.asset), fixture)
                self.assertEqual(report.status, PASS, report.failed_checks)
                self.assertTrue(report.checks)

    def test_a_synthetic_fixture_is_never_a_native_pass_or_fail(self) -> None:
        xmr = [f for f in self.fixtures if f.asset.value == "XMR"]
        reports = run_suite([MoneroWalletRpcEngine(port=1, timeout=1.0), MockRecoveryEngine(xmr[0].asset)], xmr)
        native = [r for r in reports if r.engine_kind == "native"]
        mock = [r for r in reports if r.engine_kind == "mock"]
        self.assertEqual([r.status for r in native], ["unavailable"], [r.reason for r in native])
        self.assertEqual([r.status for r in mock], ["pass"])


    def test_the_packaged_copies_match_the_files_in_the_repository(self) -> None:
        for name, text in SHIPPED_FIXTURES.items():
            with self.subTest(fixture=name):
                on_disk = (Path(__file__).parent / "fixtures" / name).read_text(encoding="utf-8")
                self.assertEqual(text, on_disk, f"{name}: the copy inside the package has drifted from tests/fixtures")

    def test_the_packaged_fixtures_are_a_usable_directory(self) -> None:
        packaged = shipped_fixtures_dir()
        self.assertTrue(packaged.is_dir(), packaged)
        self.assertEqual(sorted(p.name for p in packaged.glob("*.json")), sorted(SHIPPED_FIXTURES))

    def test_the_command_runs_with_no_fixture_argument(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main([])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("native 0 pass / 0 fail", out.getvalue())

    def test_the_default_command_exits_zero_on_a_clean_checkout(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = main(["--fixtures", str(FIXTURE_DIR)])
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn("native 0 pass / 0 fail", out.getvalue())
        self.assertIn("unavailable", out.getvalue())


if __name__ == "__main__":
    unittest.main()
