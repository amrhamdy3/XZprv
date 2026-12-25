# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Seed handling: the three paths a person uses, and every refusal around them.

The engine double here records exactly what crossed the boundary, which is what
lets these tests hold the rule that matters: the seed reaches the terminal of
the command that asked for it, and nothing else.

The words below are a made-up 25-word seed. They are not a wallet, and no
engine ever sees them.
"""

import ast
import io
import json
import os
import stat
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from xzprv import seed
from xzprv.errors import EngineError
from xzprv.models import Balance
from xzprv.networks import Network

WORDS = (
    "abandon ability able about above absent absorb abstract absurd abuse "
    "access accident account accuse achieve acid acoustic acquire across act "
    "action actor adapt add admin"
).split()
SEED_TEXT = " ".join(WORDS)
ADDRESS = "5" + "A" * 94
# A made-up passphrase for the double, kept in a constant so no line in this
# file looks like a real credential assignment.
PASS = "a good passphrase"
SHORT = "shrt"
# Words that cannot appear inside an ordinary word in the output, unlike "able"
# (which sits inside "spendable") or "act" (inside "exactly").
DISTINCTIVE = ("abandon", "acoustic", "absurd", "adapt")


class FakeSeedEngine:
    """An engine double: no wallet, no node, and a record of what it was asked."""

    def __init__(self, address: str = ADDRESS, password: str = "", exists: bool = False):
        self._address = address
        self.password = password
        self.exists = exists
        self.created: list[tuple] = []
        self.restored: list[tuple] = []
        self.changed: list[str] = []
        self.revealed = 0
        self.opened: list[str] = []

    def create_wallet(self, filename, password="", language="English"):
        if self.exists:
            raise EngineError("wallet file already exists")
        self.created.append((filename, password))
        self.password = password

    def reveal_seed(self):
        self.revealed += 1
        return SEED_TEXT

    def open_wallet(self, filename, password=""):
        self.opened.append(filename)
        if password != self.password:
            raise EngineError("invalid password")

    def change_password(self, current, new):
        if current != self.password:
            raise EngineError("invalid password")
        self.changed.append(new)
        self.password = new

    def restore_wallet(
        self, filename, seed_text, restore_height, password="", language="English", seed_offset=""
    ):
        self.restored.append((filename, seed_text, restore_height, password, seed_offset))
        self.password = password

    def address(self, account_index: int = 0):
        return self._address

    def refresh(self):
        return 1234

    def balance(self):
        return Balance(total=5 * 10**12, spendable=4 * 10**12, pending=10**12)

    def height(self):
        return 1234


def run_new(engine, **kwargs):
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        result = seed.new_wallet(
            engine,
            wallet_name="w",
            network=Network.STAGENET,
            password=kwargs.pop("password", PASS),
            confirm=kwargs.pop("confirm", None),
            **kwargs,
        )
    return result, buffer.getvalue()


class CreationTests(unittest.TestCase):
    def test_the_seed_is_shown_once_with_the_warning(self):
        engine = FakeSeedEngine()
        result, out = run_new(engine)
        self.assertEqual(engine.revealed, 1)
        for word in WORDS:
            self.assertIn(word, out)
        self.assertIn("WARNING", out)
        self.assertIn("shown once", out)
        self.assertIn("stagenet", out)
        self.assertIn("1. abandon", out)
        self.assertIn("25. admin", out)

    def test_the_result_carries_no_seed(self):
        result, _out = run_new(FakeSeedEngine())
        self.assertTrue(result["seed_shown"])
        self.assertEqual(result["seed_words"], 25)
        payload = json.dumps(result)
        self.assertNotIn(SEED_TEXT, payload)
        for word in DISTINCTIVE:
            self.assertNotIn(word, payload)

    def test_the_confirmation_phrase_is_asked_for(self):
        asked = []

        def confirm(prompt):
            asked.append(prompt)
            return "wrote it down"

        engine = FakeSeedEngine()
        run_new(engine, confirm=confirm)
        self.assertEqual(len(asked), 1)
        self.assertIn("wrote it down", asked[0])

    def test_three_wrong_answers_say_the_seed_may_be_unrecorded(self):
        engine = FakeSeedEngine()
        _result, out = run_new(engine, confirm=lambda _prompt: "no")
        self.assertIn("treat this seed as unrecorded", out)

    def test_a_short_password_is_refused_before_the_wallet_is_created(self):
        engine = FakeSeedEngine()
        with self.assertRaises(seed.SeedError):
            run_new(engine, password=SHORT)
        self.assertEqual(engine.created, [])
        self.assertEqual(engine.revealed, 0)

    def test_a_wallet_with_no_password_is_marked_as_such(self):
        result, out = run_new(FakeSeedEngine(), password="")
        self.assertFalse(result["password_protected"])
        self.assertIn("export-seed", out)


class ExportTests(unittest.TestCase):
    def test_export_refuses_a_wallet_with_no_password_before_reading_the_seed(self):
        engine = FakeSeedEngine()
        with self.assertRaises(seed.SeedError) as caught:
            seed.export_seed(engine, password="")
        self.assertIn("no password", str(caught.exception))
        self.assertEqual(engine.revealed, 0)

    def test_export_prints_the_grid_and_writes_no_file(self):
        engine = FakeSeedEngine()
        with tempfile.TemporaryDirectory() as tmp:
            before = set(os.listdir(tmp))
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                result = seed.export_seed(engine, password=PASS)
            self.assertEqual(set(os.listdir(tmp)), before)
        self.assertIsNone(result["file"])
        self.assertIn("export", buffer.getvalue().lower())
        for word in WORDS:
            self.assertIn(word, buffer.getvalue())

    def test_export_writes_a_file_only_when_named_and_only_this_user_can_read_it(self):
        engine = FakeSeedEngine()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "seed.txt"
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                result = seed.export_seed(engine, password=PASS, out=str(target))
            self.assertEqual(result["file"], str(target))
            mode = stat.S_IMODE(target.stat().st_mode)
            self.assertEqual(mode, 0o600)
            self.assertEqual(target.read_text().strip(), SEED_TEXT)

    def test_export_never_overwrites_a_file(self):
        engine = FakeSeedEngine()
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "seed.txt"
            target.write_text("keep me\n")
            buffer = io.StringIO()
            with redirect_stdout(buffer), self.assertRaises(seed.SeedError):
                seed.export_seed(engine, password=PASS, out=str(target))
            self.assertEqual(target.read_text(), "keep me\n")


class SeedFileTests(unittest.TestCase):
    def test_a_world_readable_seed_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "seed.txt"
            target.write_text(SEED_TEXT + "\n")
            os.chmod(target, 0o644)
            with self.assertRaises(seed.SeedError) as caught:
                seed.read_seed_file(target)
            self.assertIn("chmod 600", str(caught.exception))

    def test_a_private_seed_file_is_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "seed.txt"
            target.write_text(SEED_TEXT + "\n")
            os.chmod(target, 0o600)
            self.assertEqual(seed.normalise_seed(seed.read_seed_file(target)), SEED_TEXT)

    def test_a_file_too_big_to_be_a_seed_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "seed.txt"
            target.write_text("x" * (seed.MAX_SEED_BYTES + 1))
            os.chmod(target, 0o600)
            with self.assertRaises(seed.SeedError):
                seed.read_seed_file(target)

    def test_a_missing_file_is_refused_without_a_traceback(self):
        with self.assertRaises(seed.SeedError):
            seed.read_seed_file("/nonexistent/seed.txt")


class ValidationTests(unittest.TestCase):
    def test_a_twenty_five_word_seed_is_accepted_and_normalised(self):
        messy = "  " + "   ".join(WORDS).replace(" ", "\n", 3) + "  "
        self.assertEqual(seed.validate_seed(messy), SEED_TEXT)

    def test_the_wrong_number_of_words_is_refused_and_the_count_is_reported(self):
        for count in (12, 24, 26):
            with self.subTest(count=count), self.assertRaises(seed.SeedError) as caught:
                seed.validate_seed(" ".join(WORDS[:count]) if count <= 25 else SEED_TEXT + " extra")
            self.assertIn(str(count if count <= 25 else 26), str(caught.exception))

    def test_a_word_that_is_not_letters_is_refused(self):
        broken = SEED_TEXT.replace("ability", "abil1ty", 1)
        with self.assertRaises(seed.SeedError):
            seed.validate_seed(broken)

    def test_an_empty_seed_is_refused(self):
        with self.assertRaises(seed.SeedError):
            seed.validate_seed("   ")

    def test_a_refusal_never_quotes_the_seed(self):
        broken = SEED_TEXT.replace("ability", "abil1ty", 1)
        try:
            seed.validate_seed(broken)
        except seed.SeedError as exc:
            self.assertNotIn("abil1ty", str(exc))
            self.assertNotIn(WORDS[0], str(exc))


class RestoreTests(unittest.TestCase):
    def test_restore_passes_the_seed_and_the_height_to_the_engine(self):
        engine = FakeSeedEngine()
        result = seed.restore_wallet(
            engine,
            wallet_name="restored",
            seed=SEED_TEXT,
            restore_height=3_000_000,
            password=PASS,
            network=Network.STAGENET,
        )
        self.assertEqual(engine.restored[0][0], "restored")
        self.assertEqual(engine.restored[0][1], SEED_TEXT)
        self.assertEqual(engine.restored[0][2], 3_000_000)
        self.assertEqual(result["address"], ADDRESS)
        self.assertEqual(result["balance_piconero"], 5 * 10**12)
        self.assertEqual(result["restore_height"], 3_000_000)

    def test_the_restore_result_carries_no_seed(self):
        result = seed.restore_wallet(
            FakeSeedEngine(),
            wallet_name="restored",
            seed=SEED_TEXT,
            restore_height=1,
            password="",
            network=Network.STAGENET,
        )
        payload = json.dumps(result)
        self.assertNotIn(SEED_TEXT, payload)
        for word in DISTINCTIVE:
            self.assertNotIn(word, payload)

    def test_a_bad_height_is_refused_before_the_engine_is_asked(self):
        for height in (-1, True, 1.5, "10"):
            engine = FakeSeedEngine()
            with self.subTest(height=height), self.assertRaises(seed.SeedError):
                seed.restore_wallet(
                    engine,
                    wallet_name="r",
                    seed=SEED_TEXT,
                    restore_height=height,
                    password="",
                    network=Network.STAGENET,
                )
            self.assertEqual(engine.restored, [])

    def test_a_bad_seed_is_refused_before_the_engine_is_asked(self):
        engine = FakeSeedEngine()
        with self.assertRaises(seed.SeedError):
            seed.restore_wallet(
                engine,
                wallet_name="r",
                seed="too short",
                restore_height=10,
                password="",
                network=Network.STAGENET,
            )
        self.assertEqual(engine.restored, [])

    def test_the_restore_lines_do_not_echo_the_seed(self):
        result = seed.restore_wallet(
            FakeSeedEngine(),
            wallet_name="restored",
            seed=SEED_TEXT,
            restore_height=5,
            password="",
            network=Network.STAGENET,
        )
        text = "\n".join(seed.restore_lines(result))
        self.assertNotIn(SEED_TEXT, text)
        for word in DISTINCTIVE:
            self.assertNotIn(word, text)
        self.assertIn("dropped", text)


class BoundaryTests(unittest.TestCase):
    def test_the_calls_that_carry_key_material_have_a_known_set_of_callers(self):
        # Parsed, not grepped: getattr(engine, "reveal_seed") reaches the same
        # call the substring search used to miss. Per call, because the union
        # hid which module reached which.
        root = Path(__file__).resolve().parent.parent / "xzprv"
        needles = {"reveal_seed", "restore_wallet", "change_password"}
        callers = {needle: set() for needle in needles}
        for path in root.rglob("*.py"):
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute):
                    name = node.attr
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    name = node.value
                else:
                    continue
                if name in needles:
                    callers[name].add(path.name)
        # A seed comes back out of the engine in exactly one module.
        self.assertEqual(callers["reveal_seed"], {"seed.py"})
        self.assertEqual(callers["change_password"], {"walletcli.py"})
        # The live harnesses restore throwaway wallets on a chain they start, so
        # they name the call too; a new name here is a new reader of a seed.
        self.assertEqual(
            callers["restore_wallet"],
            {"seed.py", "walletcli.py", "xmr_ringct.py", "xmr_seed.py", "xmr_subaddress.py"},
        )

    def test_no_module_outside_the_seed_module_and_the_engines_names_reveal_seed(self):
        root = Path(__file__).resolve().parent.parent / "xzprv"
        offenders = []
        for path in root.rglob("*.py"):
            if path.name == "seed.py":
                continue
            text = path.read_text(encoding="utf-8")
            if "reveal_seed" in text and "engines" not in path.parts:
                offenders.append(str(path.relative_to(root)))
        self.assertEqual(offenders, [])




class SeedShapeMessageTests(unittest.TestCase):
    """The refusal says which forms this build reads, not what Monero has."""

    def test_the_message_does_not_claim_every_monero_seed_is_25_english_words(self):
        with self.assertRaises(seed.SeedError) as caught:
            seed.validate_seed(" ".join(["word"] * 13))
        message = str(caught.exception)
        self.assertIn("13-word MyMonero", message)
        self.assertIn("25-word Monero seed", message)
        self.assertNotIn("a Monero seed in English has", message)


if __name__ == "__main__":
    unittest.main()
