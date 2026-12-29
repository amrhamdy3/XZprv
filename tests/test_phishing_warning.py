# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The one line about people who ask for a seed.

A wallet's worst moment is a message from someone who says they can help, and
what they want is the 25 words. Nothing else this build prints says that nobody
legitimate ever asks for them, so the line is held here, on the two commands a
person is running when it matters: the one that shows a new seed, and the one
that restores from an old one.
"""

import unittest

from xzprv import seed
from xzprv.networks import Network

RESTORE_RESULT = {
    "wallet": "w",
    "network": "stagenet",
    "restore_height": 0,
    "address": "5" + "A" * 94,
    "balance_piconero": 0,
    "spendable_piconero": 0,
    "height": 0,
    "seed_offset_applied": False,
}


class ThePhishingLineTests(unittest.TestCase):
    def test_a_new_seed_comes_with_the_line_about_people_who_ask_for_it(self):
        warning = "\n".join(seed.creation_warning(Network.STAGENET))
        self.assertIn("anyone who asks for your seed is stealing from you", warning)

    def test_a_restore_ends_with_the_same_line(self):
        lines = "\n".join(seed.restore_lines(RESTORE_RESULT))
        self.assertIn("anyone who asks for your seed is stealing from you", lines)

    def test_the_line_names_no_channel_that_could_be_impersonated(self):
        # No phone number, no address, no link: a person who wants to check the
        # advice must not be able to follow it somewhere a stranger controls.
        for token in ("http", "@", "www.", "call "):
            self.assertNotIn(token, seed.PHISHING_WARNING.lower())


if __name__ == "__main__":
    unittest.main()
