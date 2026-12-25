# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The layers docs/threat-model.md claims, each with a test that can fail.

If a layer here stops being enforced, the test that names it fails. That is the
whole point of this file: the threat model is a claim, and these are the checks
behind the claim.
"""

import ast
import json
import re
import unittest
from pathlib import Path

from xzprv import seedformats

from xzprv.engines.xmr_rpc import MoneroWalletRpcEngine
from xzprv.errors import XzprvError
from xzprv.fixtures import fixture_from_dict
from xzprv.models import Asset, Balance, Direction, EngineKind, HistoryEntry, WalletSnapshot

ROOT = Path(__file__).resolve().parent.parent

SEED_SHAPE = re.compile(r"\b(?:[a-z]{3,9}[ \t]+){23,24}[a-z]{3,9}\b")
PRIVATE_KEY_BLOCK = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")
TOKEN_SHAPES = re.compile(
    r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"
    r"|\bgithub_pat_[A-Za-z0-9_]{20,}"
    r"|\bsk-[A-Za-z0-9]{20,}"
    r"|\bxox[baprs]-[A-Za-z0-9-]{10,}"
    r"|\bAKIA[0-9A-Z]{16}\b"
)
PASSWORD_ASSIGNMENT = re.compile(r"(?i)password\s*[:=]\s*['\"][^'\"]{3,}['\"]")
SEED_ENV_WITH_VALUE = re.compile(r"(?i)XZPRV_XMR_TEST_SEED\s*=\s*\S+")

SCANNED_SUFFIXES = {".py", ".md", ".json", ".toml", ".sh", ".txt", ""}
SKIPPED_DIRECTORIES = {".git", "__pycache__", ".venv", "build", "dist"}


WORDS = frozenset(seedformats.WORDS)

# The only fixture allowed to carry key material, and why. A v1 container cannot
# be opened in a test without the key that opens it; the key is a throwaway and
# the file says so. A second entry needs its own reason written here.
KEY_MATERIAL_ALLOWED = {
    "tests/data/backup-v1-legacy.json": (
        "a legacy v1 container fixture: the key that opens it is the only way to "
        "test opening one, and the plaintext inside says it is a throwaway"
    ),
}
HEX_VALUE = re.compile(r"^[0-9a-fA-F]{64,}$")
KEY_NAME = re.compile(r"(?i)secret|private")


def key_material_in(node, path: str = "") -> list[str]:
    """JSON paths whose name says secret or private and whose value is long hex."""

    found: list[str] = []
    if isinstance(node, dict):
        for name, value in node.items():
            where = f"{path}.{name}".lstrip(".")
            if KEY_NAME.search(str(name)):
                values = (
                    [value]
                    if isinstance(value, str)
                    else list(value.values()) if isinstance(value, dict) else []
                )
                if any(isinstance(item, str) and HEX_VALUE.match(item.strip()) for item in values):
                    found.append(where)
            found.extend(key_material_in(value, where))
    elif isinstance(node, list):
        for index, value in enumerate(node):
            found.extend(key_material_in(value, f"{path}[{index}]"))
    return found


def fixtures_carrying_key_material() -> dict[str, list[str]]:
    holders: dict[str, list[str]] = {}
    for folder in ("tests/data", "evidence"):
        for path in sorted((ROOT / folder).rglob("*.json")):
            found = key_material_in(json.loads(path.read_text(encoding="utf-8")))
            if found:
                holders[str(path.relative_to(ROOT))] = found
    return holders


def seed_shaped_windows(text: str) -> bool:
    """Whether any 25 consecutive words in this text are all from the wordlist.

    The per-line pattern cannot see a seed written one word per line, wrapped in
    a paragraph, or laid out in a markdown table. This can, and it does not fire
    on prose: 25 consecutive words that all belong to the Monero wordlist is a
    seed, not a sentence.
    """

    tokens = re.findall(r"[a-z]+", text.lower())
    for start in range(len(tokens) - 24):
        if all(token in WORDS for token in tokens[start : start + 25]):
            return True
    return False


def modules_reading_the_seed(root: Path) -> list[str]:
    """Every module outside xzprv/seed.py that reaches for reveal_seed.

    Parsed, not grepped: `getattr(engine, "reveal_seed")`, a space before the
    parenthesis, and a call split across lines all evade a substring search.
    """

    offenders: list[str] = []
    for path in (root / "xzprv").rglob("*.py"):
        if path.name == "seed.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and node.attr == "reveal_seed":
                offenders.append(f"{path.relative_to(root)}:{node.lineno}")
            elif isinstance(node, ast.Constant) and node.value == "reveal_seed":
                offenders.append(f"{path.relative_to(root)}:{node.lineno}")
    return offenders


def repository_text_files():
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        if SKIPPED_DIRECTORIES & set(path.parts):
            continue
        if path.suffix not in SCANNED_SUFFIXES:
            continue
        yield path


class SecretScanTests(unittest.TestCase):
    """Layer: no secret material in the repository, including docs and evidence."""

    def test_no_seed_shaped_line_anywhere(self) -> None:
        offenders = []
        for path in repository_text_files():
            for number, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if SEED_SHAPE.search(line):
                    offenders.append(f"{path.relative_to(ROOT)}:{number}")
        self.assertEqual(offenders, [], f"seed-shaped lines found: {offenders}")

    def test_no_seed_hidden_across_lines(self) -> None:
        # The wordlists in xzprv/data are made of wordlist words, so a window of
        # them proves nothing; every other text file has to stay clean.
        offenders = [
            str(path.relative_to(ROOT))
            for path in repository_text_files()
            if "xzprv/data" not in path.as_posix()
            and seed_shaped_windows(path.read_text(encoding="utf-8", errors="replace"))
        ]
        self.assertEqual(offenders, [], f"files that hide a seed across lines: {offenders}")

    def test_the_cross_line_scan_sees_a_seed_written_one_word_per_line(self) -> None:
        seed = "\n".join(["abandon"] * 25)
        self.assertFalse(SEED_SHAPE.search(seed), "the single-line pattern caught it, so this proves nothing")
        self.assertTrue(seed_shaped_windows(seed))

    def test_the_cross_line_scan_sees_a_seed_in_a_markdown_table(self) -> None:
        row = "| " + " | ".join(["abandon"] * 25) + " |"
        self.assertTrue(seed_shaped_windows(row))

    def test_the_cross_line_scan_does_not_fire_on_prose(self) -> None:
        prose = (
            "the wallet restores from the seed the user writes down and the chain says what it "
            "held at that block so a restore is checked against the chain and not against itself"
        )
        self.assertFalse(seed_shaped_windows(prose))

    def test_every_fixture_carrying_key_material_is_named_with_a_reason(self) -> None:
        # The scans above look for PEM blocks and seed-shaped lines. A hex secret
        # key in a fixture is neither, so it needs its own guard: named here with
        # a reason, and a second one cannot arrive quietly.
        self.assertEqual(
            set(fixtures_carrying_key_material()), set(KEY_MATERIAL_ALLOWED)
        )

    def test_the_scan_finds_the_key_in_the_legacy_fixture(self) -> None:
        found = fixtures_carrying_key_material()
        self.assertIn("tests/data/backup-v1-legacy.json", found)
        self.assertIn("secret_key", found["tests/data/backup-v1-legacy.json"])

    def test_no_private_key_block(self) -> None:
        offenders = [
            str(path.relative_to(ROOT))
            for path in repository_text_files()
            if PRIVATE_KEY_BLOCK.search(path.read_text(encoding="utf-8", errors="replace"))
        ]
        self.assertEqual(offenders, [])

    def test_no_service_tokens(self) -> None:
        offenders = [
            str(path.relative_to(ROOT))
            for path in repository_text_files()
            if TOKEN_SHAPES.search(path.read_text(encoding="utf-8", errors="replace"))
        ]
        self.assertEqual(offenders, [])

    def test_no_password_assignment(self) -> None:
        offenders = [
            str(path.relative_to(ROOT))
            for path in repository_text_files()
            if PASSWORD_ASSIGNMENT.search(path.read_text(encoding="utf-8", errors="replace"))
        ]
        self.assertEqual(offenders, [])

    def test_no_seed_in_an_environment_assignment(self) -> None:
        offenders = [
            str(path.relative_to(ROOT))
            for path in repository_text_files()
            if SEED_ENV_WITH_VALUE.search(path.read_text(encoding="utf-8", errors="replace"))
        ]
        self.assertEqual(offenders, [])


class EngineBoundaryTests(unittest.TestCase):
    """Layer: the seed never leaves the engine boundary."""

    def test_the_adapter_has_exactly_one_method_that_returns_key_material(self) -> None:
        # A wallet has to show its seed once, so one method may hand it back -
        # exactly one, named so a reader sees what it is, and no other way in.
        forbidden = ("mnemonic", "private_key", "spend_key", "view_key")
        public = [name for name in dir(MoneroWalletRpcEngine) if not name.startswith("_")]
        offenders = [name for name in public if any(word in name.lower() for word in forbidden)]
        self.assertEqual(offenders, [], f"adapter methods that could return key material: {offenders}")
        self.assertEqual({name for name in public if "seed" in name.lower()}, {"reveal_seed"})

    def test_key_material_is_read_in_one_module(self) -> None:
        # reveal_seed is the only way a seed comes back out of the engine, and
        # xzprv.seed is the only place that asks for it.
        offenders = modules_reading_the_seed(ROOT)
        self.assertEqual(offenders, [], f"modules that read a seed outside xzprv/seed.py: {offenders}")

    def test_the_scan_sees_the_seed_read_through_getattr(self) -> None:
        import tempfile

        with tempfile.TemporaryDirectory() as directory:
            package = Path(directory) / "xzprv"
            package.mkdir()
            (package / "seed.py").write_text("engine.reveal_seed()\n", encoding="utf-8")
            (package / "sneaky.py").write_text(
                'def read(engine):\n    return getattr(engine, "reveal_seed")()\n', encoding="utf-8"
            )
            self.assertEqual(modules_reading_the_seed(Path(directory)), ["xzprv/sneaky.py:2"])

    def test_snapshot_has_no_field_for_key_material(self) -> None:
        fields = set(WalletSnapshot.__dataclass_fields__)
        self.assertEqual(
            fields & {"seed", "mnemonic", "private_key", "spend_key", "view_key"},
            set(),
        )

    def test_a_fixture_that_carries_a_seed_is_refused(self) -> None:
        data = {
            "fixture_id": "bad",
            "schema_version": 1,
            "synthetic": True,
            "asset": "XMR",
            "unit": "piconero",
            "wallet": {"scenario": "x", "seed_ref": "env:XZPRV_XMR_TEST_SEED", "seed": "words words"},
            "expected": {
                "primary_address": "a",
                "addresses": ["a"],
                "balance": {"total": 1, "spendable": 1, "pending": 0},
                "history": [],
            },
        }
        with self.assertRaises(Exception):
            fixture_from_dict(data)

    def test_a_seed_ref_that_is_not_an_environment_reference_is_refused(self) -> None:
        data = {
            "fixture_id": "bad",
            "schema_version": 1,
            "synthetic": True,
            "asset": "XMR",
            "unit": "piconero",
            "wallet": {"scenario": "x", "seed_ref": "literal:some words here", "restore_height": 0},
            "expected": {
                "primary_address": "a",
                "addresses": ["a"],
                "balance": {"total": 1, "spendable": 1, "pending": 0},
                "history": [],
            },
        }
        fixture = fixture_from_dict(data)
        engine = MoneroWalletRpcEngine(port=1)
        with self.assertRaises(XzprvError):
            engine.recover(fixture)


class NetworkBoundaryTests(unittest.TestCase):
    """Layer: no network unless it is loopback."""

    def test_package_only_addresses_loopback(self) -> None:
        offenders = []
        for path in (ROOT / "xzprv").rglob("*.py"):
            text = path.read_text(encoding="utf-8")
            for host in re.findall(r"https?://([A-Za-z0-9._-]+)", text):
                if host not in {"127.0.0.1", "localhost"}:
                    offenders.append(f"{path.relative_to(ROOT)} -> {host}")
        self.assertEqual(offenders, [], f"non-loopback URLs in the package: {offenders}")


class MalformedInputTests(unittest.TestCase):
    """Layer: fail closed on malformed fixtures and config."""

    def test_unknown_top_level_key_is_refused(self) -> None:
        data = {
            "fixture_id": "x",
            "schema_version": 1,
            "synthetic": True,
            "asset": "XMR",
            "unit": "piconero",
            "surprise": 1,
            "wallet": {"scenario": "x", "seed_ref": "env:N", "restore_height": 0},
            "expected": {
                "primary_address": "a",
                "addresses": ["a"],
                "balance": {"total": 1, "spendable": 1, "pending": 0},
                "history": [],
            },
        }
        with self.assertRaises(Exception):
            fixture_from_dict(data)

    def test_negative_amount_is_refused(self) -> None:
        with self.assertRaises(Exception):
            Balance(total=-1, spendable=-1, pending=0)

    def test_history_row_with_negative_amount_is_refused(self) -> None:
        with self.assertRaises(Exception):
            HistoryEntry(
                txid="t",
                direction=Direction.IN,
                amount=-5,
                confirmations=1,
                height=1,
                is_change=False,
                label="",
            )


if __name__ == "__main__":
    unittest.main()
