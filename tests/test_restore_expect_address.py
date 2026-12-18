# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""A restore that derives the wrong wallet is a failure, not a zero balance.

A seed offset is seed material: the same 25 words with it and without it derive
two different wallets, and nothing in the phrase says which one was meant. The
only thing that can tell a restore it derived the wrong wallet is an address the
person already knows, from a payment they received or a backup. ``restore
--expect-address`` is that comparison, and these tests hold the three cases: it
matches, it does not, and nobody named an address to compare against.

The wording matters as much as the comparison, so the four lines are checked
line by line here. ``tests/test_demo_wrong_offset.py`` runs the same lines on a
real chain.
"""

import unittest

from tests.test_seed import ADDRESS, PASS, SEED_TEXT, FakeSeedEngine
from xzprv import cli, seed, walletcli
from xzprv.networks import Network

OTHER = "5" + "B" * 94
MAINNET = "4" + "C" * 94


def restore(**kwargs):
    return seed.restore_wallet(
        FakeSeedEngine(address=ADDRESS),
        wallet_name="w",
        seed=SEED_TEXT,
        restore_height=0,
        password=PASS,
        network=Network.STAGENET,
        **kwargs,
    )


class ComparisonTests(unittest.TestCase):
    def test_an_address_that_matches_is_a_match(self):
        result = restore(expect_address=ADDRESS)
        self.assertTrue(result["address_matches_expected"])
        self.assertEqual(result["expected_address"], ADDRESS)

    def test_a_different_address_is_not_a_match(self):
        result = restore(expect_address=OTHER)
        self.assertFalse(result["address_matches_expected"])
        self.assertEqual(result["address"], ADDRESS)
        self.assertEqual(result["expected_address"], OTHER)

    def test_no_expected_address_makes_no_claim(self):
        result = restore()
        self.assertIsNone(result["address_matches_expected"])
        self.assertEqual(result["expected_address"], "")

    def test_the_expected_address_is_trimmed(self):
        result = restore(expect_address=f"  {OTHER}\n")
        self.assertFalse(result["address_matches_expected"])
        self.assertEqual(result["expected_address"], OTHER)

    def test_an_expected_address_that_is_not_text_is_refused(self):
        with self.assertRaises(seed.SeedError):
            restore(expect_address=123)


class FourLineTests(unittest.TestCase):
    def lines(self, expect=OTHER):
        result = restore(expect_address=expect)
        self.result = result
        return seed.wrong_wallet_lines(result, result["expected_address"])

    def test_it_prints_four_lines(self):
        self.assertEqual(len(self.lines()), 4)

    def test_the_first_line_names_the_wallet_the_restore_derived(self):
        self.assertEqual(self.lines()[0], f"the restored wallet derives {ADDRESS}")

    def test_the_second_line_names_the_wallet_that_was_meant(self):
        self.assertEqual(self.lines()[1], f"the address you expected is {OTHER}")

    def test_the_third_line_says_the_payment_will_never_arrive(self):
        lines = self.lines()
        self.assertEqual(
            lines[2],
            "those are two different wallets: this one holds "
            f"{self.result['balance_piconero']} piconero and will never receive the payment",
        )

    def test_the_fourth_line_names_the_flag_that_fixes_it(self):
        self.assertIn("--seed-offset", self.lines()[3])
        self.assertIn("restore again", self.lines()[3])

    def test_the_lines_never_carry_the_seed(self):
        text = "\n".join(self.lines())
        for word in SEED_TEXT.split()[:3]:
            self.assertNotIn(word, text)


class ParserTests(unittest.TestCase):
    def parse(self, *extra):
        return cli.build_parser().parse_args(
            ["restore", "--seed-stdin", "--height", "0", "--wallet", "w", *extra]
        )

    def test_the_option_is_a_restore_option(self):
        args = self.parse("--expect-address", OTHER)
        self.assertEqual(args.expect_address, OTHER)

    def test_it_defaults_to_no_expected_address(self):
        self.assertEqual(self.parse().expect_address, "")


class ValidationTests(unittest.TestCase):
    def check(self, address, network="stagenet"):
        return walletcli._expected_address(
            type("Args", (), {"expect_address": address, "network": network})()
        )

    def test_no_address_needs_no_check(self):
        self.assertEqual(self.check(""), "")

    def test_an_address_on_this_network_is_accepted(self):
        self.assertEqual(self.check(ADDRESS), ADDRESS)

    def test_a_string_that_is_not_an_address_is_refused_before_a_node_starts(self):
        with self.assertRaises(seed.SeedError):
            self.check("not an address")

    def test_an_address_from_another_network_is_refused(self):
        with self.assertRaises(seed.SeedError) as caught:
            self.check(MAINNET)
        self.assertIn("mainnet", str(caught.exception))
        self.assertIn("stagenet", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
