# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The check catalogue must match the checks the harness actually runs.

A named check is a promise about what a green run means. If someone adds a
check without describing it, or renames one, this test fails.
"""

import unittest
from pathlib import Path

from xzprv.acceptance import CHECK_CATALOGUE, run_checks
from xzprv.engines.mock import MockRecoveryEngine
from xzprv.fixtures import load_fixtures

FIXTURE_DIR = Path(__file__).parent / "fixtures"


class CheckCatalogueTests(unittest.TestCase):
    def test_every_emitted_check_is_described(self):
        for fixture in load_fixtures(FIXTURE_DIR):
            snapshot = MockRecoveryEngine(fixture.asset).recover(fixture)
            names = {check.name for check in run_checks(fixture, snapshot)}
            undescribed = names - set(CHECK_CATALOGUE)
            self.assertEqual(undescribed, set(), f"{fixture.fixture_id} emits undescribed checks")

    def test_catalogue_has_no_dead_entries(self):
        emitted = set()
        for fixture in load_fixtures(FIXTURE_DIR):
            snapshot = MockRecoveryEngine(fixture.asset).recover(fixture)
            emitted |= {check.name for check in run_checks(fixture, snapshot)}
        # Some checks only fire in context: change_outputs_match needs a fixture
        # with change rows, native_output_not_synthetic needs a native engine,
        # and recovery_is_repeatable is added by run_acceptance, not run_checks.
        allowed_unused = {
            "change_outputs_match",
            "native_output_not_synthetic",
            "recovery_is_repeatable",
        }
        dead = set(CHECK_CATALOGUE) - emitted - allowed_unused
        self.assertEqual(dead, set(), f"catalogue describes checks nobody runs: {sorted(dead)}")

    def test_every_description_is_a_phrase_of_a_useful_length(self):
        for name, description in CHECK_CATALOGUE.items():
            self.assertGreater(len(description), 15, name)
            self.assertFalse(description.endswith("."), f"{name} should not end with a period")


if __name__ == "__main__":
    unittest.main()
