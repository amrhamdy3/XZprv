# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Networks: which one is the default, and which one is not one flag away.

The shaped addresses here are shaped like addresses and are not addresses: one
network's initial character followed by padding, which is enough for the guard
these tests cover and useless as a destination. The three integrated addresses
below are well formed and still not for funds: see the comment above them.
"""

import unittest

from xzprv.networks import (
    ADDRESS_LENGTH,
    ADDRESS_LENGTH_INTEGRATED,
    DEFAULT_NETWORK,
    MAINNET_WARNING,
    Network,
    NetworkRefused,
    classify_address,
    describe_address_network,
    profile,
    require_allowed,
    warning_lines,
)


# Well-formed integrated addresses, built for this test and never for funds.
# Each is the same 32-byte key twice (the ed25519 base point, which is a valid
# public key) plus the 8-byte payment id 0102030405060708, the network's
# integrated-address prefix and the four-byte keccak checksum Monero uses.
# Decoding one gives 77 bytes: prefix, spend key, view key, payment id, checksum,
# which is 106 base58 characters. The standard address for the same keys is 95.
INTEGRATED_MAINNET = (
    "4Eg5YUa1AeHJ8QgRfFWTzmJ8QgRfFWTzmJ8QgRfFWTzmJ7suhUXwdrDJ8QgRfFWTzmJ8QgRfFWTzmJ8QgRfFWTzmJ4ZpuK5r3vN1zwAybH"
)
INTEGRATED_STAGENET = (
    "5Et7dKUxpFPJ8QgRfFWTzmJ8QgRfFWTzmJ8QgRfFWTzmJ7suhUXwdrDJ8QgRfFWTzmJ8QgRfFWTzmJ8QgRfFWTzmJ4ZpuK5r3vN1ueAXqH"
)
INTEGRATED_TESTNET = (
    "A6Dd2jEGT1PJ8QgRfFWTzmJ8QgRfFWTzmJ8QgRfFWTzmJ7suhUXwdrDJ8QgRfFWTzmJ8QgRfFWTzmJ8QgRfFWTzmJ4ZpuK5r3vN1uRN81q"
)


def shaped(initial: str) -> str:
    return initial + "A" * (ADDRESS_LENGTH - 1)


class ProfileTests(unittest.TestCase):
    def test_stagenet_is_the_default(self):
        self.assertIs(DEFAULT_NETWORK, Network.STAGENET)

    def test_only_mainnet_requires_an_opt_in(self):
        self.assertTrue(profile(Network.MAINNET).requires_opt_in)
        self.assertFalse(profile(Network.STAGENET).requires_opt_in)
        self.assertFalse(profile(Network.TESTNET).requires_opt_in)

    def test_each_network_has_its_own_flag_and_ports(self):
        flags = {item.flag for item in (profile(n) for n in Network)}
        self.assertEqual(len(flags), len(Network))
        ports = {item.daemon_rpc_port for item in (profile(n) for n in Network)}
        self.assertEqual(len(ports), len(Network))
        # Mainnet is monerod's default network, so it has no flag of its own.
        self.assertEqual(profile(Network.MAINNET).flag, "")
        self.assertEqual(profile(Network.STAGENET).flag, "--stagenet")

    def test_profile_accepts_a_name_or_an_enum(self):
        self.assertIs(profile("stagenet").network, Network.STAGENET)
        self.assertIs(profile(Network.STAGENET).network, Network.STAGENET)

    def test_an_unknown_network_is_refused(self):
        with self.assertRaises(NetworkRefused):
            profile("regtest")


class GateTests(unittest.TestCase):
    def test_stagenet_is_allowed_with_no_opt_in(self):
        self.assertIs(require_allowed(Network.STAGENET).network, Network.STAGENET)

    def test_mainnet_is_refused_without_the_opt_in(self):
        with self.assertRaises(NetworkRefused) as caught:
            require_allowed(Network.MAINNET)
        self.assertIn("--accept-mainnet-risk", str(caught.exception))
        self.assertIn("stagenet", str(caught.exception))

    def test_mainnet_is_allowed_with_the_opt_in(self):
        self.assertIs(require_allowed(Network.MAINNET, opt_in=True).network, Network.MAINNET)

    def test_the_warning_is_only_for_the_network_that_needs_it(self):
        self.assertEqual(warning_lines(Network.STAGENET), ())
        self.assertEqual(warning_lines(Network.MAINNET), MAINNET_WARNING)

    def test_the_warning_says_the_five_things_it_has_to_say(self):
        text = " ".join(MAINNET_WARNING).lower()
        self.assertIn("real money", text)
        self.assertIn("cannot be recalled", text)
        self.assertIn("will not give it back", text)
        self.assertIn("tested on stagenet only", text)
        self.assertIn("not audited", text)


class AddressClassificationTests(unittest.TestCase):
    def test_mainnet_initials(self):
        self.assertIs(classify_address(shaped("4")), Network.MAINNET)
        self.assertIs(classify_address(shaped("8")), Network.MAINNET)

    def test_stagenet_initials(self):
        self.assertIs(classify_address(shaped("5")), Network.STAGENET)
        self.assertIs(classify_address(shaped("7")), Network.STAGENET)

    def test_testnet_initials(self):
        for initial in ("9", "A", "B"):
            with self.subTest(initial=initial):
                self.assertIs(classify_address(shaped(initial)), Network.TESTNET)

    def test_wrong_length_is_not_an_address_on_any_network(self):
        self.assertIsNone(classify_address(shaped("5")[:-1]))
        self.assertIsNone(classify_address(shaped("5") + "A"))
        self.assertIsNone(classify_address(""))
        self.assertIsNone(classify_address("SYNTH-XMR-PRIMARY"))

    def test_an_integrated_address_is_an_address_on_its_network(self):
        for address, network in (
            (INTEGRATED_MAINNET, Network.MAINNET),
            (INTEGRATED_STAGENET, Network.STAGENET),
            (INTEGRATED_TESTNET, Network.TESTNET),
        ):
            with self.subTest(address=address[:4]):
                self.assertEqual(len(address), ADDRESS_LENGTH_INTEGRATED)
                self.assertIs(classify_address(address), network)

    def test_an_integrated_address_is_named_as_one(self):
        self.assertEqual(describe_address_network(INTEGRATED_STAGENET), "stagenet address (integrated)")
        self.assertEqual(describe_address_network(shaped("5")), "stagenet address")

    def test_a_long_string_with_no_network_initial_is_unknown(self):
        self.assertIsNone(classify_address("Z" + "A" * (ADDRESS_LENGTH_INTEGRATED - 1)))

    def test_an_initial_no_network_uses_is_unknown(self):
        self.assertIsNone(classify_address(shaped("Z")))

    def test_the_description_names_the_network_or_says_it_is_unknown(self):
        self.assertEqual(describe_address_network(shaped("5")), "stagenet address")
        self.assertIn("not an address", describe_address_network("nope"))

    def test_whitespace_is_not_a_network(self):
        self.assertIs(classify_address("  " + shaped("5") + "  "), Network.STAGENET)


if __name__ == "__main__":
    unittest.main()
