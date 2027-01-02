# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The wrong-offset demo cannot rot: its document, its evidence and its output agree.

``docs/demo-wrong-offset.md`` shows a stranger the exact commands and the exact
output of ``xzprv demo-wrong-offset``. Two things keep that honest.

The offline half, which runs everywhere, compares the document to the captured
run in ``evidence/wrong-offset-demo.json``: the transcript, the four lines the
tool prints when it catches the wrong restore, the exit code, and the promise
that the run left no wallet file and no seed behind.

The live half, which needs ``XZPRV_MONERO_BIN``, runs the whole demonstration
again on a throwaway local stagenet chain and compares the new transcript, line
for line, to the document. If the tool's wording changes and the document does
not, this fails.
"""

import json
import os
import re
import unittest
from pathlib import Path

from xzprv.live import xmr_demo

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs" / "demo-wrong-offset.md"
EVIDENCE = ROOT / "evidence" / "wrong-offset-demo.json"
# A source archive carries the package and its tests, not the repository's docs,
# scripts, requirements or workflows. The tests below read those, so they skip in
# an unpacked sdist rather than failing on a file the archive never had.
REPO_ONLY = (ROOT / "docs").is_dir() and (ROOT / "scripts").is_dir()
REPO_ONLY_REASON = "reads files a source archive does not carry"

MONERO_BIN = os.environ.get("XZPRV_MONERO_BIN", "")

BEGIN = "<!-- demo-transcript:begin -->"
END = "<!-- demo-transcript:end -->"


def documented_transcript() -> str:
    """The transcript block of the document, without its markdown fence."""

    text = DOC.read_text(encoding="utf-8")
    if BEGIN not in text or END not in text:
        raise AssertionError("docs/demo-wrong-offset.md has no transcript block")
    block = text.split(BEGIN, 1)[1].split(END, 1)[0]
    lines = block.strip("\n").splitlines()
    if lines and lines[0].startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines)


def documented_four_lines() -> str:
    """The tool's four lines, as the document prints them with that run's addresses."""

    text = DOC.read_text(encoding="utf-8")
    marker = "This is what the tool printed at step 4, with the addresses of that run:"
    if marker not in text:
        raise AssertionError("docs/demo-wrong-offset.md has no four-line block")
    rest = text.split(marker, 1)[1]
    if "```text" not in rest:
        raise AssertionError(
            "docs/demo-wrong-offset.md has no ```text block after the four-line sentence"
        )
    block = rest.split("```text", 1)[1].split("```", 1)[0]
    return block.strip("\n")


class SeedGuardTests(unittest.TestCase):
    def test_a_seed_on_one_line_is_caught(self):
        self.assertTrue(looks_like_a_seed(" ".join(["word"] * 25)))

    def test_a_seed_written_one_word_per_line_is_caught(self):
        self.assertTrue(looks_like_a_seed("\n".join(["word"] * 25)))

    def test_a_sentence_is_not_a_seed(self):
        self.assertFalse(looks_like_a_seed(" ".join(["word"] * 24)))
        self.assertFalse(looks_like_a_seed(" ".join(["Word"] * 25)))
        self.assertFalse(looks_like_a_seed(" ".join(["word"] * 24) + " 1234"))


@unittest.skipUnless(REPO_ONLY, REPO_ONLY_REASON)
class CapturedRunTests(unittest.TestCase):
    """What the committed run and the document say, checked without binaries."""

    @classmethod
    def setUpClass(cls):
        cls.report = json.loads(EVIDENCE.read_text(encoding="utf-8"))

    def test_the_document_matches_the_captured_run(self):
        self.assertEqual(documented_transcript(), self.report["transcript"].rstrip("\n"))

    def test_the_captured_run_passed_every_step(self):
        self.assertEqual(self.report["status"], "pass")
        self.assertTrue(self.report["summary"]["the_tool_caught_it"])
        self.assertTrue(self.report["summary"]["the_fix_worked"])
        self.assertEqual(len(self.report["steps"]), 5)

    def test_the_tool_refused_the_wrong_restore(self):
        step = self.report["steps"][3]
        self.assertNotEqual(step["exit_code"], 0)
        self.assertEqual(len(step["lines"]), 4)
        self.assertNotIn("restored demo-wrong", step["stdout"])
        self.assertEqual(step["stderr"], "")

    def test_the_four_lines_name_both_wallets_and_the_flag(self):
        step = self.report["steps"][3]
        plain = self.report["steps"][0]["address_without_offset"]
        paid = self.report["steps"][0]["address_with_offset"]
        self.assertEqual(step["lines"][0], f"the restored wallet derives {plain}")
        self.assertEqual(step["lines"][1], f"the address you expected is {paid}")
        self.assertEqual(
            step["lines"][2],
            "those are two different wallets: this one holds 0 piconero and will never receive the payment",
        )
        self.assertEqual(
            step["lines"][3],
            "restore again with --seed-offset and the passphrase this wallet was made with",
        )

    def test_the_document_prints_the_same_four_lines_with_that_run_s_addresses(self):
        self.assertEqual(documented_four_lines(), "\n".join(self.report["steps"][3]["lines"]))

    def test_the_restore_that_fails_was_not_given_the_offset(self):
        step = self.report["steps"][2]
        self.assertFalse(step["offset_given"])
        self.assertIn("--expect-address", step["command"])
        self.assertNotIn("--seed-offset", step["command"])

    def test_the_restore_that_works_was_given_the_offset(self):
        step = self.report["steps"][4]
        self.assertEqual(step["exit_code"], 0)
        self.assertIn("--seed-offset", step["command"])
        self.assertEqual(step["address"], self.report["steps"][0]["address_with_offset"])
        self.assertEqual(step["balance_piconero"], xmr_demo.AMOUNT)

    def test_the_captured_run_left_no_wallet_and_no_seed_behind(self):
        self.assertTrue(self.report["workdir_deleted"])
        self.assertEqual(self.report["wallet_files_left"], [])
        self.assertEqual(self.report["seed"]["words"], 25)
        for value in _strings(self.report):
            self.assertFalse(
                looks_like_a_seed(value),
                "the captured run appears to contain a 25-word seed",
            )

    def test_the_funded_restore_prints_the_seed_warning(self):
        # d6bee13 added this warning to the restore's output on 29 Dec, four days
        # after this run was captured, and nothing compared per-step stdout, so
        # the committed file described a tree that no longer existed.
        stdout = self.report["steps"][4]["stdout"]
        self.assertIn("Nobody who can help you needs these words", stdout)

    def test_the_captured_run_was_offline_and_peerless(self):
        self.assertTrue(self.report["offline"])
        self.assertTrue(self.report["peerless"])
        self.assertEqual(self.report["daemon"]["nettype"], "stagenet")
        self.assertEqual(self.report["daemon"]["peers"], 0)


@unittest.skipUnless(MONERO_BIN, "set XZPRV_MONERO_BIN to run the documented demonstration")
class LiveDemoTests(unittest.TestCase):
    """The documented commands, run again, compared to the document."""

    report = None

    @classmethod
    def setUpClass(cls):
        cls.report = xmr_demo.run(MONERO_BIN)

    def test_the_new_run_still_matches_the_document(self):
        self.assertEqual(self.report["status"], "pass", self.report["steps"])
        self.assertEqual(self.report["transcript"].rstrip("\n"), documented_transcript())

    def test_the_tool_caught_the_wrong_restore_again(self):
        step = self.report["steps"][3]
        self.assertNotEqual(step["exit_code"], 0)
        self.assertEqual(len(step["lines"]), 4)
        self.assertNotIn("restored demo-wrong", step["stdout"])

    def test_the_offset_restore_returned_the_funded_wallet(self):
        step = self.report["steps"][4]
        self.assertEqual(step["exit_code"], 0)
        self.assertEqual(step["balance_piconero"], xmr_demo.AMOUNT)
        self.assertEqual(step["address"], self.report["steps"][0]["address_with_offset"])

    def test_each_step_prints_what_the_committed_run_printed(self):
        committed = json.loads(EVIDENCE.read_text(encoding="utf-8"))
        self.assertEqual(len(self.report["steps"]), len(committed["steps"]))
        for fresh, old in zip(self.report["steps"], committed["steps"]):
            self.assertEqual(
                normalise_stdout(fresh.get("stdout") or ""),
                normalise_stdout(old.get("stdout") or ""),
                f"step {fresh.get('step')} prints something the committed run did not",
            )

    def test_the_run_deleted_every_wallet_it_made(self):
        self.assertTrue(self.report["workdir_deleted"])
        self.assertEqual(self.report["wallet_files_left"], [])


# Values a fresh run cannot reproduce: addresses, txids, heights, amounts, ports
# and the run's own timestamps. Everything else is prose, and prose drift is what
# this test is for.
_NORMALISERS = (
    (re.compile(r"\b[48][1-9A-HJ-NP-Za-km-z]{94}\b"), "<address>"),
    (re.compile(r"\b[59][1-9A-HJ-NP-Za-km-z]{94}\b"), "<address>"),
    (re.compile(r"\b[0-9a-f]{64}\b"), "<hex>"),
    (re.compile(r"\b\d+ piconero\b"), "<amount>"),
    (re.compile(r"height \d+"), "height <n>"),
    (re.compile(r"127\.0\.0\.1:\d+"), "127.0.0.1:<port>"),
)


def normalise_stdout(text: str) -> str:
    """A step's output with the values that change from run to run replaced."""

    for pattern, replacement in _NORMALISERS:
        text = pattern.sub(replacement, text)
    return text

def looks_like_a_seed(value: str) -> bool:
    """Whether a string reads as a 25-word seed, however it is laid out.

    The words are counted after splitting on any whitespace, because a seed
    written one word per line is still a seed: a pattern that only allowed
    single spaces between words could not match it, and this guard is the only
    thing between a demo run and a committed seed.
    """

    words = value.split()
    return len(words) == 25 and all(re.fullmatch(r"[a-z]+", word) for word in words)


def _strings(value):
    """Every string in a JSON document, so a test can search all of it."""

    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


if __name__ == "__main__":
    unittest.main()
