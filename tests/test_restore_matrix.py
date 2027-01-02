# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The restore matrix, offline: the catalogue, the comparison and the packaging.

The live half of the matrix needs the official Monero binaries and lives in
``tests/test_matrix_live.py``. Everything here runs with no node, no funds and
no network, and holds the parts that can be wrong without one: a check with no
description, a comparison that reports a different wallet as a success, and a
test double that finds its way into the package.
"""

import re
import unittest
from pathlib import Path

from xzprv import seedformats
from xzprv.live import xmr_matrix

ROOT = Path(__file__).resolve().parent.parent


def recorded_checks(source: str) -> set[str]:
    """The check names a module actually records, read from its source.

    One pattern, on `record(` calls only. Reading more loosely - any lower-case
    string alone on a line - made this count RPC method names as checks.
    """

    return set(re.findall(r'record\(\s*"([a-z0-9_]+)"', source))


class CatalogueTests(unittest.TestCase):
    def test_every_check_has_a_description(self):
        for name in xmr_matrix.MATRIX_CHECKS:
            self.assertGreater(len(xmr_matrix.MATRIX_CHECKS[name]), 40, name)

    def test_every_description_is_one_sentence_without_a_period(self):
        for name, description in xmr_matrix.MATRIX_CHECKS.items():
            self.assertFalse(description.endswith("."), name)
            self.assertEqual(description.count(". "), 0, name)
            self.assertTrue(description[0].islower(), name)

    def test_no_description_outlives_its_check(self):
        source = (ROOT / "xzprv" / "live" / "xmr_matrix.py").read_text(encoding="utf-8")
        dead = set(xmr_matrix.MATRIX_CHECKS) - recorded_checks(source)
        self.assertEqual(dead, set(), f"descriptions nobody runs: {sorted(dead)}")

    def test_a_name_that_only_appears_as_a_bare_string_is_not_recorded(self):
        """The scan counts `record("...")` calls, nothing else.

        It used to also accept any lower-case string on a line of its own, which
        in this file matches two RPC method names (`get_transactions`,
        `restore_deterministic_wallet`). A description whose `record()` call was
        deleted would then still look recorded, and the test that exists to
        notice exactly that would stay green.
        """

        source = '\n'.join(
            [
                '        "a_check_nobody_runs",',
                '        "get_transactions",',
                '    checks.record("a_check_that_is_run", True, "detail")',
            ]
        )
        self.assertEqual(recorded_checks(source), {"a_check_that_is_run"})

    def test_recording_an_undescribed_check_is_refused(self):
        checks = xmr_matrix.Checks()
        with self.assertRaises(xmr_matrix.MatrixError):
            checks.record("a_check_nobody_described", True, "detail")

    def test_a_recorded_check_keeps_its_detail(self):
        checks = xmr_matrix.Checks()
        checks.record("offset_restore_matches_the_chain", True, "address, balance and ids match")
        self.assertEqual(checks.passed, 1)
        self.assertEqual(checks.rows[0]["detail"], "address, balance and ids match")


class CellTests(unittest.TestCase):
    def test_the_matrix_has_the_four_kinds(self):
        self.assertEqual(
            [cell.id for cell in xmr_matrix.CELLS],
            ["legacy-25", "seed-offset", "wallet-password", "polyseed-16"],
        )

    def test_every_cell_states_all_four_things(self):
        for cell in xmr_matrix.CELLS:
            for field in ("holds", "tool_does", "chain_says", "check_compares"):
                self.assertTrue(getattr(cell, field).strip(), f"{cell.id}.{field} is empty")

    def test_every_cell_names_a_seed_kind_this_build_reads(self):
        for cell in xmr_matrix.CELLS:
            self.assertIn(cell.kind, seedformats.SEED_KINDS, cell.id)

    def test_the_unproven_list_names_its_source(self):
        self.assertTrue(xmr_matrix.UNPROVEN)
        for item in xmr_matrix.UNPROVEN:
            self.assertIn("docs/", item["source"], item["cell"])
            self.assertGreater(len(item["why"]), 80)

    def test_the_polyseed_cell_is_recorded_as_unproven_for_the_chain(self):
        parts = " ".join(item["cell"] for item in xmr_matrix.UNPROVEN)
        self.assertIn("polyseed", parts)


class ProvenLabelTests(unittest.TestCase):
    """A cell is called proven only when passing it proved a restore."""

    def cell(self, cell_id):
        return next(cell for cell in xmr_matrix.CELLS if cell.id == cell_id)

    def test_a_restore_cell_with_its_whole_set_passing_is_proven(self):
        checks = xmr_matrix.Checks()
        for name in xmr_matrix.CELL_CHECK_SETS["legacy-25"]:
            checks.record(name, True, "matches")
        report = xmr_matrix._cell_report(self.cell("legacy-25"), checks, {})
        self.assertEqual(report["status"], "proven")

    def test_a_cell_that_records_fewer_checks_than_its_shape_is_failed(self):
        checks = xmr_matrix.Checks()
        checks.record("legacy_seed_restores_the_address_the_chain_paid", True, "matches")
        report = xmr_matrix._cell_report(self.cell("legacy-25"), checks, {})
        self.assertEqual(report["status"], "failed")

    def test_the_polyseed_cell_records_a_refusal_and_is_not_proven(self):
        checks = xmr_matrix.Checks()
        for name in xmr_matrix.REFUSAL_CHECK_SETS["polyseed-16"]:
            checks.record(name, True, "refused")
        report = xmr_matrix._cell_report(self.cell("polyseed-16"), checks, {})
        self.assertEqual(report["status"], "refusal recorded")
        self.assertNotEqual(report["status"], "proven")

    def test_a_failing_check_is_failed_whatever_the_cell(self):
        checks = xmr_matrix.Checks()
        checks.record("the_pinned_engine_refuses_a_polyseed_and_says_why", False, "accepted")
        report = xmr_matrix._cell_report(self.cell("polyseed-16"), checks, {})
        self.assertEqual(report["status"], "failed")

    def test_every_cell_is_a_restore_cell_the_polyseed_included(self):
        """The polyseed cell was marked "not a restore" while only a refusing
        engine could run it. It now restores whenever the engine reads the
        format, so the label comes from the checks that ran instead: refusal
        checks alone still make it a refusal, never a proven restore.
        """

        self.assertEqual([cell.id for cell in xmr_matrix.CELLS if not cell.proves_a_restore], [])
        refusal = xmr_matrix.Checks()
        for name in xmr_matrix.REFUSAL_CHECK_SETS["polyseed-16"]:
            refusal.record(name, True, "refused")
        cell = next(item for item in xmr_matrix.CELLS if item.id == "polyseed-16")
        self.assertEqual(xmr_matrix._cell_report(cell, refusal, {})["status"], "refusal recorded")


class ComparisonTests(unittest.TestCase):
    expected = {
        "address": "5paidaddress",
        "balance": 3 * 10**12,
        "txids": ["abc123"],
    }

    def test_a_matching_restore_passes_and_says_what_matched(self):
        ok, detail = xmr_matrix.compare(self.expected, dict(self.expected, ok=True))
        self.assertTrue(ok)
        self.assertIn("address, balance and transaction ids match", detail)

    def test_a_different_address_fails_and_names_both_wallets(self):
        observed = {"ok": True, "address": "5otherwallet", "balance": 0, "txids": []}
        ok, detail = xmr_matrix.compare(self.expected, observed)
        self.assertFalse(ok)
        self.assertIn("5otherwallet", detail)
        self.assertIn("5paidaddress", detail)
        self.assertIn("two different wallets", detail)
        self.assertNotIn("empty", detail.lower())

    def test_a_balance_one_piconero_out_fails(self):
        observed = {"ok": True, "address": "5paidaddress", "balance": 3 * 10**12 - 1, "txids": ["abc123"]}
        ok, detail = xmr_matrix.compare(self.expected, observed)
        self.assertFalse(ok)
        self.assertIn("balance does not", detail)

    def test_a_missing_transaction_fails(self):
        observed = {"ok": True, "address": "5paidaddress", "balance": 3 * 10**12, "txids": []}
        ok, detail = xmr_matrix.compare(self.expected, observed)
        self.assertFalse(ok)
        self.assertIn("abc123", detail)

    def test_an_engine_refusal_is_a_failure_that_quotes_the_refusal(self):
        ok, detail = xmr_matrix.compare(self.expected, {"ok": False, "error": "bad word list"})
        self.assertFalse(ok)
        self.assertIn("bad word list", detail)


class PackagingTests(unittest.TestCase):
    def test_the_test_tree_is_not_packaged(self):
        pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
        listed = re.search(r"packages = \[(.*?)\]", pyproject, re.S)
        self.assertIsNotNone(listed)
        names = re.findall(r'"([^"]+)"', listed.group(1))
        self.assertNotIn("tests", names)
        self.assertFalse([name for name in names if name.startswith("tests")], names)

    def test_the_defect_double_says_what_it_is_in_its_first_line(self):
        source = (ROOT / "tests" / "doubles" / "raw_bytes_derivation.py").read_text(encoding="utf-8")
        docstring = source.split('"""')[1]
        self.assertIn("Reproduces a defect on purpose", docstring.splitlines()[0])

    def test_the_wordlist_is_listed_for_the_source_archive(self):
        manifest = (ROOT / "MANIFEST.in").read_text(encoding="utf-8")
        self.assertIn("recursive-include xzprv/data *", manifest)

    def test_the_wordlist_ships_with_the_package(self):
        data = ROOT / "xzprv" / "data" / "polyseed-english.txt"
        self.assertTrue(data.is_file())
        self.assertEqual(len(seedformats.WORDS), 2048)


if __name__ == "__main__":
    unittest.main()
