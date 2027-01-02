# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The cell script's own wiring, without a node: the report and the evidence file.

The cell is run by CI where a NameError in the evidence step costs a whole monero
build, so the script's plumbing is held here: `run` is stubbed, and what is left
is the argument handling, the decoder default, the exit code and the evidence
file it writes. Run 53293636927 failed on exactly this - `polyseed_evidence` was
used and never imported - after the build and the cell had already succeeded.
"""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import polyseed_matrix_cell  # noqa: E402

from xzprv.live import xmr_matrix  # noqa: E402


def report() -> dict:
    address = xmr_matrix.POLYSEED_CELL_ADDRESS_MAINNET
    names = sorted(xmr_matrix.CELL_CHECK_SETS["polyseed-16"])
    return {
        "run": "polyseed matrix cell",
        "chain": {"nettype": "fakechain", "height": 21},
        "engine": {"wallet_rpc_version": "0.18.1.0"},
        "decoder": {"used": True, "name": "the reference", "source": "in the tree", "reason": ""},
        "status": "pass",
        "cell": {
            "id": "polyseed-16",
            "status": "proven",
            "checks": [{"check": name, "ok": True, "detail": "stubbed"} for name in names],
            "detail": {
                "decoder": {"name": "the reference", "address": address, "agrees_with_the_engine": True},
                "expected_address": address,
                "engine_address": address,
                "blocks_mined_for_this_cell": 20,
                "coinbase_piconero": 12 * 10**12,
                "coinbase_transactions": 20,
                "restored": {"address": address, "balance": 12 * 10**12, "txids": ["a" * 64]},
                "offline_reading": {"birthday_month": "2026-07", "secret_fingerprint": "dc51500026ba23d7"},
                "phrase_id": "monero-functional-wallet-py",
                "phrase_source": "monero tests/functional_tests/wallet.py:108-110",
            },
        },
        "controls": [
            {"control": name, "must_fail": True, "observed_failed": True, "observed": "x"}
            for name in sorted(xmr_matrix.CONTROL_DESCRIPTIONS)
        ],
    }


class ScriptTests(unittest.TestCase):
    def setUp(self):
        self.workdir = Path(tempfile.mkdtemp(prefix="xzprv-cell-script-"))
        self.addCleanup(shutil.rmtree, self.workdir, True)
        self.provenance = self.workdir / "provenance.json"
        self.provenance.write_text(
            json.dumps(
                {
                    "engine": {"commit": "a" * 40, "binaries": {"monerod": {"sha256": "b" * 64}}},
                    "reproduce": {"workflow": ".github/workflows/polyseed-master.yml"},
                }
            ),
            encoding="utf-8",
        )

    def run_main(self, argv):
        with mock.patch.object(polyseed_matrix_cell, "run", lambda *a, **k: report()):
            return polyseed_matrix_cell.main(argv)

    def test_a_passing_cell_writes_the_evidence_file_and_exits_zero(self):
        out = self.workdir / "evidence.json"
        code = self.run_main(
            [
                "--monero-bin",
                "/nonexistent",
                "--provenance",
                str(self.provenance),
                "--evidence-out",
                str(out),
            ]
        )
        self.assertEqual(code, 0)
        evidence = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(evidence["schema"], "xzprv.evidence.polyseed-cell/1")
        self.assertEqual(evidence["status"]["status"], "proven")
        self.assertEqual(evidence["phrase"]["id"], "monero-functional-wallet-py")

    def test_the_default_expectation_is_not_the_engine(self):
        """With no decoder in the tree the expectation is the reference, not the engine."""

        out = self.workdir / "evidence.json"
        self.run_main(
            ["--monero-bin", "/nonexistent", "--provenance", str(self.provenance), "--evidence-out", str(out)]
        )
        evidence = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(evidence["expectation"]["address"]["derived_by"], "decoder")

    def test_an_engine_only_run_is_refused_when_a_decoder_is_required(self):
        """--engine-only is the diagnostic shape, and it cannot pass the gate."""

        code = self.run_main(
            [
                "--monero-bin",
                "/nonexistent",
                "--provenance",
                str(self.provenance),
                "--engine-only",
                "--require-decoder",
            ]
        )
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
