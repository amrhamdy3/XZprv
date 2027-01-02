# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The polyseed cell, offline: a checked restore, and a refusal that is not one.

The live cell needs a Monero build that reads a 16-word phrase, and no release
does: the pinned v0.18.5.5 answers one with ``Electrum-style word list failed
verification``. ``tests/test_matrix_live.py`` runs the cell for real when
``XZPRV_MONERO_BIN`` points at a build that reads the format.

Everything here runs with no binary, no node and no funds. It drives the same
cell code against a scripted wallet RPC and a scripted chain, so the two things
a refusal-only cell cannot show are held here: that a reading engine's restore is
compared with the chain on address, balance and coinbase history, and that the
comparison fails, naming both wallets, when the restored wallet is not the one
the chain paid.
"""

import hashlib
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from xzprv import seedformats
from xzprv.live import xmr_matrix
from xzprv.live.xmr_testnet import ChainFacts

# What this chain pays for a block. Constant, so a sum of coinbase outputs is
# arithmetic a reader can check by eye.
REWARD = 600_000_000_000
COINBASE_UNLOCK_BLOCKS = 60
# How many blocks a cell mines in these tests. The module's own default is
# asserted against it rather than used as a default argument, so this file
# imports and runs against a tree where the cell has no such constant yet: the
# tests fail one by one instead of the file failing to load.
CELL_BLOCKS = 20


def address_for(seed: str) -> str:
    """A stagenet-shaped address that is a function of the phrase and nothing else."""

    return "5" + hashlib.sha256(("xzprv double " + " ".join(seed.split())).encode()).hexdigest()


class FakeWalletRpc:
    """A wallet RPC with just enough of the real one, and a chain behind it.

    It models the calls the matrix makes and nothing else: an unknown method is
    an assertion, not a silent empty answer, so a cell that grows a new call
    fails here rather than passing on a double that guessed.
    """

    def __init__(self, *, reads_polyseed: bool = True, drifts_on_restore: bool = False):
        self.reads_polyseed = reads_polyseed
        # Models a restore that lands in a different wallet from the one the
        # phrase derived the first time: the first restore names the wallet the
        # chain is paid at, every later one derives something else.
        self.drifts_on_restore = drifts_on_restore
        self.polyseed_restores = 0
        self.wallet_dir: Path | None = None
        self.wallets: dict[str, dict] = {}
        self.open_wallet: str | None = None
        self.blocks: list[dict] = []
        self.restore_heights: list[int] = []
        self.refusals: list[str] = []

    # -- the chain ---------------------------------------------------------
    @property
    def tip(self) -> int:
        return len(self.blocks)

    def mine(self, address: str, blocks: int) -> None:
        for _ in range(blocks):
            height = len(self.blocks) + 1
            self.blocks.append(
                {
                    "height": height,
                    "txid": hashlib.sha256(f"coinbase {height}".encode()).hexdigest(),
                    "amount": REWARD,
                    "address": address,
                }
            )

    def facts(self) -> ChainFacts:
        return ChainFacts(
            nettype="stagenet",
            tip=self.tip,
            coinbase=[
                {
                    "height": row["height"],
                    "txid": row["txid"],
                    "amount": row["amount"],
                    "unlock_time": 0,
                }
                for row in self.blocks
            ],
        )

    def paid_to(self, address: str) -> list[dict]:
        return [row for row in self.blocks if row["address"] == address]

    # -- the RPC surface ---------------------------------------------------
    def rpc(self, port: int, method: str, params: dict | None = None, timeout: float = 20.0) -> dict:
        handler = getattr(self, f"_{method}", None)
        if handler is None:
            raise AssertionError(f"the matrix called an RPC this double does not model: {method}")
        return handler(dict(params or {}))

    def _address_for(self, seed: str) -> str:
        return address_for(seed)

    def _write(self, name: str) -> None:
        assert self.wallet_dir is not None
        (self.wallet_dir / name).write_text("a wallet file\n", encoding="utf-8")

    def _open(self, name: str) -> dict:
        self.open_wallet = name
        return self.wallets[name]

    def _create_wallet(self, params: dict) -> dict:
        seed = " ".join(seedformats.WORDS[: seedformats.LEGACY_WORDS])
        name = str(params["filename"])
        self.wallets[name] = {"seed": seed, "address": self._address_for(seed), "restore_height": 0}
        self._write(name)
        self._open(name)
        return {}

    def _restore_deterministic_wallet(self, params: dict) -> dict:
        seed = " ".join(str(params.get("seed", "")).split())
        height = int(params.get("restore_height", 0))
        self.restore_heights.append(height)
        if len(seed.split()) == seedformats.POLYSEED_WORDS and not self.reads_polyseed:
            self.refusals.append(seed)
            raise RuntimeError(
                "restore_deterministic_wallet: {'code': -1, 'message': 'Electrum-style word list "
                "failed verification'}"
            )
        name = str(params["filename"])
        address = self._address_for(seed + str(params.get("seed_offset") or ""))
        if len(seed.split()) == seedformats.POLYSEED_WORDS:
            self.polyseed_restores += 1
            if self.drifts_on_restore and self.polyseed_restores > 1:
                address = address_for(seed + " a different wallet")
        self.wallets[name] = {
            "seed": seed,
            "address": address,
            "restore_height": height,
            "refreshed": False,
        }
        self._write(name)
        self._open(name)
        return {}

    def _open_wallet(self, params: dict) -> dict:
        self._open(str(params["filename"]))
        return {}

    def _close_wallet(self, params: dict) -> dict:
        self.open_wallet = None
        return {}

    def _refresh(self, params: dict) -> dict:
        if self.open_wallet:
            self.wallets[self.open_wallet]["refreshed"] = True
        return {"busy": False}

    def _query_key(self, params: dict) -> dict:
        return {"key": self.wallets[self.open_wallet]["seed"]}

    def _get_address(self, params: dict) -> dict:
        return {"address": self.wallets[self.open_wallet]["address"]}

    def _rows(self) -> list[dict]:
        wallet = self.wallets[self.open_wallet]
        if not wallet.get("refreshed", True):
            return []
        return [
            row for row in self.paid_to(wallet["address"]) if int(row["height"]) >= wallet["restore_height"]
        ]

    def _get_balance(self, params: dict) -> dict:
        rows = self._rows()
        total = sum(int(row["amount"]) for row in rows)
        unlocked = sum(
            int(row["amount"]) for row in rows if self.tip - int(row["height"]) + 1 >= COINBASE_UNLOCK_BLOCKS
        )
        return {"balance": total, "unlocked_balance": unlocked}

    def _get_transfers(self, params: dict) -> dict:
        rows = self._rows()
        return {"in": [{"txid": row["txid"], "amount": row["amount"], "height": row["height"]} for row in rows]}

    def _get_info(self, params: dict) -> dict:
        return {"height": self.tip + 1, "nettype": "stagenet", "version": "0.18.5.5-release"}


class FakeChain:
    """The parts of ``LocalMoneroChain`` the polyseed cell uses."""

    def __init__(self, rpc: FakeWalletRpc, wallet_dir: Path):
        self.rpc = rpc
        self.wallet_port = 41000
        self.daemon_port = 41001
        self.wallet_dir = wallet_dir
        rpc.wallet_dir = wallet_dir

    def mine(self, address: str, blocks: int, timeout: float = 300.0) -> int:
        self.rpc.mine(address, blocks)
        return self.rpc.tip

    def chain_facts(self) -> ChainFacts:
        return self.rpc.facts()


class CellHarness(unittest.TestCase):
    """One scripted engine and one scripted chain per test, patched into the cell."""

    reads_polyseed = True
    drifts_on_restore = False

    def setUp(self):
        self.workdir = Path(tempfile.mkdtemp(prefix="xzprv-polyseed-cell-"))
        self.addCleanup(shutil.rmtree, self.workdir, True)
        self.rpc = FakeWalletRpc(
            reads_polyseed=self.reads_polyseed,
            drifts_on_restore=self.drifts_on_restore,
        )
        self.chain = FakeChain(self.rpc, self.workdir)
        patcher = mock.patch.object(xmr_matrix, "_rpc", self.rpc.rpc)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_cell(self, *, blocks: int = CELL_BLOCKS, decoder: dict | None = "default", controls=None):
        # The proven shape needs an expectation that is not the engine, so the
        # default here is a scripted decoder that names the address this double's
        # engine derives. Pass decoder=None for the engine-only diagnostic shape.
        if decoder == "default":
            decoder = {"address": address_for(xmr_matrix.POLYSEED_CELL_PHRASE), "name": "a scripted decoder"}
        checks = xmr_matrix.Checks()
        detail = xmr_matrix.cell_polyseed(
            self.chain, checks, blocks=blocks, decoder=decoder, controls=controls
        )
        cell = next(item for item in xmr_matrix.CELLS if item.id == "polyseed-16")
        return checks, detail, xmr_matrix._cell_report(cell, checks, detail)


class AReadingEngineTests(CellHarness):
    """An engine that reads the format: the cell must be a checked restore."""

    def test_the_restore_is_compared_with_the_chain_and_the_cell_is_proven(self):
        checks, detail, report = self.run_cell()
        self.assertEqual(checks.failed, [], report["checks"])
        self.assertEqual(report["status"], "proven")
        self.assertTrue(detail["engine_reads_polyseed"])
        names = {row["check"] for row in checks.rows}
        # The exact set, not a subset: a cell that stops recording a check is a
        # failed report, not a smaller proof.
        self.assertEqual(names, set(xmr_matrix.CELL_CHECK_SETS["polyseed-16"]))

    def test_the_expected_balance_is_the_coinbase_this_cell_mined_and_no_one_else_s(self):
        # Blocks mined before the cell belong to another wallet: a cell that
        # summed the whole chain would compare against someone else's money.
        self.chain.mine("5a payer address", 3)
        checks, detail, _report = self.run_cell(blocks=7)
        row = next(
            item
            for item in checks.rows
            if item["check"] == "polyseed_restore_balance_equals_the_chain_coinbase"
        )
        self.assertTrue(row["ok"], row["detail"])
        self.assertEqual(detail["coinbase_piconero"], 7 * REWARD)
        self.assertEqual(detail["coinbase_transactions"], 7)
        self.assertNotIn(3 * REWARD, [detail["coinbase_piconero"]])

    def test_the_history_check_counts_the_coinbase_transactions_the_chain_has(self):
        checks, detail, _report = self.run_cell(blocks=5)
        row = next(
            item
            for item in checks.rows
            if item["check"] == "polyseed_restore_names_the_coinbase_transactions"
        )
        self.assertTrue(row["ok"], row["detail"])
        self.assertEqual(len(detail["restored"]["txids"]), 5)

    def test_the_phrase_alone_names_the_wallet_with_no_height_from_the_user(self):
        checks, detail, _report = self.run_cell()
        row = next(
            item
            for item in checks.rows
            if item["check"] == "polyseed_restore_needs_no_height_from_the_user"
        )
        self.assertTrue(row["ok"], row["detail"])
        self.assertIn(0, self.rpc.restore_heights)

    def test_the_report_carries_no_phrase(self):
        _checks, detail, _report = self.run_cell()
        self.assertNotIn(xmr_matrix.POLYSEED_VECTOR, repr(detail))


class TheControlsTests(CellHarness):
    """Every control has to be observed failing, in the same pipeline as the cell."""

    def test_every_control_is_observed_failing_and_recorded_with_its_message(self):
        controls = xmr_matrix.Controls()
        _checks, detail, _report = self.run_cell(controls=controls)
        self.assertEqual(controls.unobserved, [])
        self.assertEqual(set(detail["controls_run"]), set(xmr_matrix.CONTROL_DESCRIPTIONS))
        for row in controls.rows:
            self.assertTrue(row["observed_failed"], row["control"])
            self.assertTrue(row["observed"], row["control"])
            self.assertTrue(row["detail"], row["control"])


class ADecoderThatIsNotTheEngineTests(CellHarness):
    """The expectation comes from the decoder, which is the defect being fixed.

    The cell used to take the address it mined and compared against from the
    engine's own first restore of the same phrase, so it would have passed just
    as well if the engine misread the format the same way twice. These tests hold
    the shape that replaces it: the decoder names the address, the chain is paid
    there, and the engine has to reach it.
    """

    def test_the_chain_is_paid_at_the_address_the_decoder_names(self):
        decoder = {"address": address_for(xmr_matrix.POLYSEED_CELL_PHRASE), "name": "a scripted decoder"}
        checks, detail, report = self.run_cell(decoder=decoder)
        self.assertEqual(checks.failed, [], report["checks"])
        self.assertEqual(report["status"], "proven")
        names = [row["check"] for row in checks.rows]
        self.assertIn("polyseed_decoder_derives_the_address_the_engine_restores", names)
        self.assertTrue(detail["decoder"]["agrees_with_the_engine"])
        self.assertEqual(detail["expected_address"], decoder["address"])
        self.assertIn("decoder", detail["expected_address_source"])
        self.assertIn(decoder["address"], [row["address"] for row in self.rpc.blocks])

    def test_a_decoder_that_names_another_address_fails_the_cell_and_names_both(self):
        wrong = "5decoderaddress" + "0" * 60
        checks, _detail, report = self.run_cell(decoder={"address": wrong, "name": "a scripted decoder"})
        row = next(
            item
            for item in checks.rows
            if item["check"] == "polyseed_decoder_derives_the_address_the_engine_restores"
        )
        self.assertFalse(row["ok"])
        self.assertIn(wrong, row["detail"])
        self.assertIn(address_for(xmr_matrix.POLYSEED_CELL_PHRASE), row["detail"])
        self.assertEqual(report["status"], "failed")

    def test_the_same_wallet_on_another_network_is_not_a_derivation_defect(self):
        """A prefix difference is a network fact, not a wrong wallet.

        The engine's own reading picks which published form this chain uses, and
        the check is that it is one of them; both strings are recorded with the
        network each decodes to, so a reader can see which one ran.
        """

        wallet = address_for(xmr_matrix.POLYSEED_CELL_PHRASE)
        decoder = {
            "address": "4mainnet-form",
            "addresses": {"mainnet": "4mainnet-form", "stagenet": wallet, "testnet": "9testnet-form"},
            "name": "a scripted decoder",
        }
        checks, detail, report = self.run_cell(decoder=decoder)
        self.assertEqual(checks.failed, [], report["checks"])
        self.assertEqual(report["status"], "proven")
        self.assertEqual(detail["network_form"], "stagenet")
        self.assertEqual(detail["published_forms"]["stagenet"], wallet)
        self.assertEqual(detail["expected_address"], wallet)

    def test_a_decoder_whose_wallet_is_on_no_published_form_fails(self):
        decoder = {
            "address": "4mainnet-form",
            "addresses": {"mainnet": "4mainnet-form", "stagenet": "5another-wallet"},
            "name": "a scripted decoder",
        }
        checks, detail, report = self.run_cell(decoder=decoder)
        row = next(
            item
            for item in checks.rows
            if item["check"] == "polyseed_decoder_derives_the_address_the_engine_restores"
        )
        self.assertFalse(row["ok"])
        self.assertEqual(detail["network_form"], "not one of the published forms")
        self.assertEqual(report["status"], "failed")

    def test_without_a_decoder_the_report_says_the_expectation_came_from_the_engine(self):
        checks, detail, report = self.run_cell(decoder=None)
        self.assertIsNone(detail["decoder"])
        self.assertIn("engine's own reading", detail["expected_address_source"])
        names = [row["check"] for row in checks.rows]
        self.assertNotIn("polyseed_decoder_derives_the_address_the_engine_restores", names)
        # Not proven, and the missing check is what says why: a short set is a
        # failed report, not a smaller proof.
        self.assertEqual(report["status"], "failed")


class ARestoreOfAnotherWalletTests(CellHarness):
    """The comparison must fail, and name both wallets, when the restore differs."""

    drifts_on_restore = True

    def test_the_address_check_fails_and_names_both_wallets(self):
        checks, _detail, report = self.run_cell()
        row = next(
            item
            for item in checks.rows
            if item["check"] == "polyseed_restore_returns_the_address_the_chain_paid"
        )
        self.assertFalse(row["ok"])
        self.assertIn("two different wallets", row["detail"])
        self.assertIn(address_for(xmr_matrix.POLYSEED_CELL_PHRASE), row["detail"])
        self.assertEqual(report["status"], "failed")

    def test_a_failing_cell_is_never_called_proven(self):
        _checks, _detail, report = self.run_cell()
        self.assertNotEqual(report["status"], "proven")
        self.assertNotEqual(report["status"], "refusal recorded")


class ARefusingEngineTests(CellHarness):
    """The pinned release's answer: a refusal, recorded as a refusal."""

    reads_polyseed = False

    def test_the_refusal_is_recorded_and_is_not_a_proven_restore(self):
        checks, detail, report = self.run_cell()
        self.assertEqual(checks.failed, [], report["checks"])
        self.assertEqual(report["status"], "refusal recorded")
        self.assertFalse(detail["engine_reads_polyseed"])
        self.assertIn("word list", detail["engine_refusal"])
        self.assertEqual(detail["wallet_file_left_behind"], [])

    def test_no_restore_check_is_recorded_for_a_refused_phrase(self):
        checks, _detail, _report = self.run_cell()
        names = [row["check"] for row in checks.rows]
        self.assertIn("the_pinned_engine_refuses_a_polyseed_and_says_why", names)
        self.assertNotIn("polyseed_restore_returns_the_address_the_chain_paid", names)

    def test_a_refusal_leaves_the_unproven_list_saying_so(self):
        parts = xmr_matrix.unproven_parts(polyseed_restore_proven=False)
        self.assertTrue(any("polyseed-16" == item["cell"] for item in parts))
        proven = xmr_matrix.unproven_parts(polyseed_restore_proven=True)
        self.assertFalse(any(item["cell"] == "polyseed-16" for item in proven))
        # The rest of the list is not about the restore and stays either way.
        for parts_list in (parts, proven):
            self.assertTrue(any("mainnet" in item["part"] for item in parts_list))


class ConstantsTests(unittest.TestCase):
    def test_the_cell_mines_the_number_of_blocks_it_reports(self):
        self.assertEqual(xmr_matrix.POLYSEED_BLOCKS, CELL_BLOCKS)


class StatusTests(unittest.TestCase):
    """A cell's label comes from the checks that ran, not from a fixed field."""

    def cell(self):
        return next(item for item in xmr_matrix.CELLS if item.id == "polyseed-16")

    def test_refusal_checks_alone_are_a_refusal(self):
        checks = xmr_matrix.Checks()
        for name in xmr_matrix.REFUSAL_CHECK_SETS["polyseed-16"]:
            checks.record(name, True, "refused")
        self.assertEqual(xmr_matrix.cell_status(self.cell(), checks), "refusal recorded")

    def test_the_full_restore_set_makes_the_cell_proven(self):
        checks = xmr_matrix.Checks()
        for name in xmr_matrix.CELL_CHECK_SETS["polyseed-16"]:
            checks.record(name, True, "matches")
        self.assertEqual(xmr_matrix.cell_status(self.cell(), checks), "proven")

    def test_a_short_set_is_a_failed_report_not_a_smaller_proof(self):
        checks = xmr_matrix.Checks()
        checks.record("polyseed_restore_returns_the_address_the_chain_paid", True, "matches")
        self.assertEqual(xmr_matrix.cell_status(self.cell(), checks), "failed")

    def test_no_checks_at_all_is_failed_not_proven(self):
        self.assertEqual(xmr_matrix.cell_status(self.cell(), xmr_matrix.Checks()), "failed")


if __name__ == "__main__":
    unittest.main()
