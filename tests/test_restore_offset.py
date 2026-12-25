# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The seed offset reaches the engine from the command line, and its absence is loud.

A wallet made with a seed offset is a different wallet from the same seed
without one, and nothing in the phrase records that the offset existed. Until
this change the CLI had no way to pass one at all, so a user with an offset
wallet could not restore it: the surface was narrower than the engine, which is
the same class of defect as a birth height invented from a fork table.

These tests hold the two halves: the offset goes through when it is given, and a
restore without one says what it cannot know.
"""

import io
import unittest
from contextlib import redirect_stdout

from tests.test_seed import FakeSeedEngine
from xzprv import cli, seed
from xzprv.engines.xmr_rpc import MoneroWalletRpcEngine
from xzprv.errors import EngineError
from xzprv.networks import Network

SEED_TEXT = " ".join(["word"] * 25)
OFFSET = "an offset passphrase"
PASS = "a long enough password"


class AdapterTests(unittest.TestCase):
    def engine(self):
        engine = MoneroWalletRpcEngine(port=1)
        captured = {}

        def fake_call(method, params=None, timeout=None):
            captured["method"] = method
            captured["params"] = dict(params or {})
            return {}

        engine._call = fake_call  # type: ignore[assignment]
        return engine, captured

    def test_the_offset_is_sent_to_the_engine(self):
        engine, captured = self.engine()
        engine.restore_wallet("w", SEED_TEXT, 0, "", seed_offset=OFFSET)
        self.assertEqual(captured["method"], "restore_deterministic_wallet")
        self.assertEqual(captured["params"]["seed_offset"], OFFSET)

    def test_without_an_offset_the_parameter_is_absent(self):
        engine, captured = self.engine()
        engine.restore_wallet("w", SEED_TEXT, 0, "")
        self.assertNotIn("seed_offset", captured["params"])

    def test_an_offset_that_is_not_text_is_refused(self):
        engine, captured = self.engine()
        # EngineError, not Exception: a typo that made restore_wallet raise
        # AttributeError used to satisfy this test just as well as a refusal.
        with self.assertRaises(EngineError) as caught:
            engine.restore_wallet("w", SEED_TEXT, 0, "", seed_offset=123)
        self.assertIn("a seed offset must be text", str(caught.exception))
        self.assertEqual(captured, {})


class RestoreResultTests(unittest.TestCase):
    def run_restore(self, **kwargs):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            result = seed.restore_wallet(
                FakeSeedEngine(),
                wallet_name="w",
                seed=SEED_TEXT,
                restore_height=0,
                password=PASS,
                network=Network.STAGENET,
                **kwargs,
            )
            lines = seed.restore_lines(result)
        return result, lines, buffer.getvalue()

    def test_the_result_says_whether_an_offset_was_applied(self):
        with_offset, _, _ = self.run_restore(seed_offset=OFFSET)
        without, _, _ = self.run_restore()
        self.assertTrue(with_offset["seed_offset_applied"])
        self.assertFalse(without["seed_offset_applied"])

    def test_a_restore_without_an_offset_names_the_risk(self):
        _, lines, _ = self.run_restore()
        text = "\n".join(lines)
        self.assertIn("no seed offset was given", text)
        self.assertIn("different wallet", text)
        self.assertIn("--seed-offset", text)

    def test_a_restore_with_an_offset_says_which_wallet_it_is(self):
        _, lines, _ = self.run_restore(seed_offset=OFFSET)
        text = "\n".join(lines)
        self.assertIn("a seed offset was applied", text)
        self.assertNotIn("no seed offset was given", text)

    def test_the_offset_never_appears_in_the_result_or_the_lines(self):
        result, lines, _ = self.run_restore(seed_offset=OFFSET)
        self.assertNotIn(OFFSET, repr(result))
        self.assertNotIn(OFFSET, "\n".join(lines))


class ParserTests(unittest.TestCase):
    def parse(self, *extra):
        return cli.build_parser().parse_args(
            ["restore", "--seed-stdin", "--height", "0", "--wallet", "w", *extra]
        )

    def test_the_offset_is_a_restore_option(self):
        args = self.parse("--seed-offset", OFFSET)
        self.assertEqual(args.seed_offset, OFFSET)

    def test_a_restore_without_the_option_defaults_to_no_offset(self):
        args = self.parse()
        self.assertEqual(args.seed_offset, "")


if __name__ == "__main__":
    unittest.main()
