# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The restore matrix: four kinds of seed, restored and then checked against the chain.

The question this run answers is the one a wallet cannot answer about itself:
**after a restore, is this the wallet the chain says it should be?**

Four kinds of thing a person can hold, and for each one what this build does
with it, what the chain says the answer is, and what the check compares:

===============  ==========================  =============================  ============================
kind             what the user holds         what the tool does             what the check compares
===============  ==========================  =============================  ============================
legacy-25        the 25 words, a restore      restores through the engine    the address, the balance and
                 height, and a wallet         at the height the user names   the transaction ids, against
                 password                                                    the coinbase and the payment
                                                                             the daemon reports
seed-offset      the 25 words, a restore      restores with the offset the   the same three, against a
                 height, a seed offset        user names, which the engine   wallet that was paid on this
                 passphrase, and a wallet     applies to the derived key     chain through that offset
                 password
wallet-password  the 25 words and a wallet    restores, then reopens the     the address, which the
                 password                     restored file with the         password must not change,
                                              password, and with a wrong     and the engine's refusal of
                                              one                          a wrong password
polyseed-16      the 16 words, which carry    restores the same 16 words     the coinbase outputs this
                 the birthday themselves      into a fresh wallet, on an     chain paid the address the
                                              engine that reads the format,  words derive, read from the
                                              and records the refusal when   daemon; or the engine's
                                              it does not                    refusal, when it cannot read
                                                                             the format at all
===============  ==========================  =============================  ============================

Two properties matter more than coverage, and the checks are written to hold
them:

1. **A wrong passphrase or a wrong offset fails loudly.** A restore with a
   missing or wrong offset derives a *different valid wallet* with a zero
   balance. Reported as "restored, 0 XMR" that reads like a lost wallet. Every
   comparison here names the address the chain paid and the address the restore
   produced, and says plainly that they are two different wallets.
2. **Every check says what it proves, in a sentence.** ``MATRIX_CHECKS`` is the
   catalogue, ``tests/test_restore_matrix.py`` fails if a check runs without a
   description or a description outlives its check, and the same file holds the
   offline half (the polyseed codec and the passphrase mask) to published
   vectors.

The polyseed cell runs in one of two shapes, and which one it took is in the
report rather than in a comment. An engine that reads the format gets the same
treatment as the other three cells: a wallet restored from the 16 words and
compared with the chain on address, balance and coinbase history. An engine that
does not - the pinned release v0.18.5.5 is one - gets its refusal recorded as a
proven behaviour of that engine, and the cell is labelled ``refusal recorded``
rather than ``proven``, because a refusal is not a restore.

What this run does not prove either way: anything about mainnet, or about a chain
mature enough to hide amounts, because the chain here is a throwaway local
stagenet node with no peers; and that the address an engine derives from the 16
words is the address another implementation derives, because the restore is
compared with the same engine's own reading of the same phrase (see
``docs/restore-matrix.md``).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .. import seedformats
from ..errors import XzprvError
from .xmr_testnet import LocalMoneroChain, LiveHarnessError, _rpc, _rpc_plain

# What the payer sends to each wallet under test. Small and throwaway: this
# chain exists for the length of one run and is deleted with it.
AMOUNT = 3 * 10**12
# Coinbase outputs unlock after 60 blocks; 75 leaves room to spend.
BLOCKS_BEFORE_PAYMENT = 75
# A file secret for throwaway wallets. It protects a file that is deleted at the
# end of the run and never touches a key.
FILE_SECRET = "matrix-file-secret"
OTHER_FILE_SECRET = "matrix-file-secret-two"
# A seed offset for throwaway wallets. Recorded only as a fingerprint: an offset
# is secret material, and it is what turns one seed into a different wallet.
SEED_OFFSET = "matrix offset passphrase"
WRONG_OFFSET = "matrix offset passphrasf"

# A published polyseed vector: tevador/polyseed tests/tests.c, g_phrase_en1,
# which that file encodes from a fixed 19-byte secret and a fixed time. It is a
# test vector, not anyone's wallet, and it is used here to prove what the pinned
# engine does with a polyseed phrase.
POLYSEED_VECTOR = (
    "raven tail swear infant grief assist regular lamp "
    "duck valid someone little harsh puppy airport language"
)
# Blocks mined to the wallet the phrase derives. Fewer than the legacy row mines,
# because this cell pays one wallet and then reads every coinbase output back;
# the coinbase rows are compared whether they have matured or not.
POLYSEED_BLOCKS = 20

MATRIX_CHECKS: dict[str, str] = {
    "legacy_seed_restores_the_address_the_chain_paid": (
        "a legacy 25-word seed restores to the address the payment was sent to, which the daemon's "
        "transaction says independently of the wallet"
    ),
    "legacy_restore_balance_equals_the_chain_payment": (
        "the restored wallet reports exactly the amount the chain shows was paid to it"
    ),
    "legacy_restore_names_the_chain_transaction": (
        "the restored wallet's history contains the transaction id the daemon found in a block"
    ),
    "the_comparison_can_fail": (
        "the same comparison, given an expectation one piconero too high, reports a failure: a green "
        "result is not a rubber stamp"
    ),
    "a_wallet_password_does_not_change_the_restored_wallet": (
        "restoring the same seed under a different file password derives the same address, so the "
        "password protects the file and is not part of the seed"
    ),
    "a_wrong_wallet_password_is_refused_by_the_engine": (
        "the engine refuses to open the restored file with the wrong password, so a wrong password is "
        "a loud failure and never an empty wallet"
    ),
    "a_seed_offset_changes_the_wallet_it_derives": (
        "the same seed restored with a seed offset derives a different address, which is why an "
        "offset the user forgets is a different wallet and not an empty one"
    ),
    "offset_restore_matches_the_chain": (
        "a seed restored with the offset it was created with returns the address, balance and "
        "transaction the chain paid"
    ),
    "a_missing_offset_is_reported_as_a_different_wallet": (
        "a restore that omits the offset is reported as a failure that names both addresses, instead "
        "of a success with a zero balance"
    ),
    "a_wrong_offset_is_reported_as_a_different_wallet": (
        "a restore with the wrong offset is reported the same way: a different wallet, named, not an "
        "empty one"
    ),
    "the_pinned_engine_refuses_a_polyseed_and_says_why": (
        "the engine this build pins rejects a 16-word polyseed with an error naming the word list, so "
        "it fails loudly instead of restoring a different wallet"
    ),
    "a_refused_polyseed_leaves_no_wallet_behind": (
        "after that refusal no wallet file exists under the name that was asked for, so a refusal "
        "cannot be mistaken for a restore"
    ),
    "polyseed_engine_reads_the_format": (
        "the engine this run used restored the published 16-word vector instead of refusing it, so it "
        "reads the format and the rest of this cell is a restore rather than a refusal"
    ),
    "polyseed_restore_returns_the_address_the_chain_paid": (
        "the 16 words, restored into a fresh wallet, derive the address the chain paid, which the "
        "daemon's own coinbase outputs name independently of the wallet"
    ),
    "polyseed_restore_balance_equals_the_chain_coinbase": (
        "the restored wallet reports exactly the coinbase the chain shows was paid to that address, "
        "summed from the blocks this cell mined and no others"
    ),
    "polyseed_restore_names_the_coinbase_transactions": (
        "the restored wallet's history contains every coinbase transaction the daemon has at the "
        "heights this cell mined, so the restore found the money and not only the address"
    ),
    "the_polyseed_comparison_can_fail": (
        "the same comparison, given a polyseed expectation one piconero too high, reports a failure: a "
        "green polyseed cell is not a rubber stamp"
    ),
    "polyseed_restore_needs_no_height_from_the_user": (
        "the same 16 words restored with no height given derive the same address, because the phrase "
        "carries the wallet's birthday and a polyseed restore does not ask for one"
    ),
}


UNPROVEN: tuple[dict, ...] = (
    {
        "cell": "polyseed-16",
        "part": "restore from the chain, with the address and balance compared",
        # The one entry a polyseed cell can settle: it leaves the list when a
        # cell proved a restore, and stays when the engine could only refuse.
        "settled_by": "polyseed_restore",
        "why": (
            "polyseed is in Monero master (src/mnemonics/polyseed: PR #10765 merged 20 Sep 2026, and "
            "the buffer-wipe follow-up #11385 merged 2 Oct 2026) but in no release. The newest release, "
            "v0.18.5.5, rejects a 16-word phrase with 'Electrum-style word list failed verification'. "
            "An engine that refuses it leaves the restore unproven, and recording the refusal as proven "
            "is not the same thing as proving the restore"
        ),
        "source": "monero-project/monero PR #11385 (see docs/restore-matrix.md for the link)",
    },
    {
        "cell": "polyseed-16 with a passphrase",
        "part": "restore from the chain with the right passphrase and with the wrong one",
        "why": (
            "the same engine gap. What is proven offline in tests/test_seedformats.py is worse than a "
            "missing feature: a wrong passphrase decrypts to a phrase that still passes its checksum "
            "with a different secret, so the format cannot detect it and only a chain comparison can"
        ),
        "source": (
            "monero-project/monero src/mnemonics/polyseed/polyseed.cpp on master (see "
            "docs/restore-matrix.md for the link)"
        ),
    },
    {
        "cell": "polyseed-16 across implementations",
        "part": "that the address an engine derives from the 16 words is the address another wallet derives",
        "why": (
            "the cell restores the phrase into a second wallet on the same engine and compares it with "
            "the chain, so it proves the phrase survives a restore and that the money is where the "
            "phrase says. It does not prove that a different implementation reading the same 16 words "
            "derives the same wallet, because no second implementation of the format was used here; "
            "the legacy row has that comparison in scripts/two_wallet_check.py, and a polyseed has none"
        ),
        "source": "docs/restore-matrix.md, the two-wallet comparison section",
    },
    {
        "cell": "all four kinds",
        "part": "behaviour on mainnet, and on a chain mature enough to hide amounts",
        "why": (
            "the chain here is a local, peerless stagenet node on a young hard fork. Nothing in this "
            "run says anything about mainnet, and the run never holds or moves real funds"
        ),
        "source": "docs/status.md",
    },
)


def unproven_parts(*, polyseed_restore_proven: bool) -> list[dict]:
    """The parts this run leaves unproven, given what its own cells established.

    A polyseed cell that proved a restore settles the first entry and nothing
    else: the passphrase restore and the cross-implementation comparison are not
    what restoring an unencrypted vector shows, so they stay on the list either
    way.
    """

    return [
        item
        for item in UNPROVEN
        if not (polyseed_restore_proven and item.get("settled_by") == "polyseed_restore")
    ]


class MatrixError(XzprvError):
    """The run could not be carried out, and why."""


@dataclass
class Checks:
    """Named checks, each one thing this run claims to have established."""

    rows: list[dict] = field(default_factory=list)

    def record(self, name: str, ok: bool, detail: str = "") -> bool:
        if name not in MATRIX_CHECKS:
            raise MatrixError(f"check {name!r} has no description in MATRIX_CHECKS")
        self.rows.append({"check": name, "ok": bool(ok), "detail": detail})
        return bool(ok)

    @property
    def passed(self) -> int:
        return sum(1 for row in self.rows if row["ok"])

    @property
    def failed(self) -> list[str]:
        return [row["check"] for row in self.rows if not row["ok"]]

    def as_list(self) -> list[dict]:
        return list(self.rows)


@dataclass(frozen=True)
class Cell:
    """One row of the matrix: what is held, what is done, what is compared."""

    id: str
    kind: str
    holds: str
    tool_does: str
    chain_says: str
    check_compares: str
    # True when this cell's checks are a restore compared against the chain, so
    # passing them proves the restore. The polyseed cell is False: its checks
    # prove that the pinned engine refuses a 16-word phrase, and a refusal is a
    # proven behaviour, not a proven restore. Without this the cell was labelled
    # "proven" while its own chain_says line said it was unproven.
    proves_a_restore: bool = True


CELLS: tuple[Cell, ...] = (
    Cell(
        id="legacy-25",
        kind=seedformats.LEGACY_KIND,
        holds="the 25 words, a restore height, and a wallet password",
        tool_does="restores through the engine at the height the user names",
        chain_says="the coinbase outputs and the payment transaction, read from the daemon",
        check_compares="the restored address, balance and transaction ids against the chain",
    ),
    Cell(
        id="seed-offset",
        kind=seedformats.LEGACY_KIND,
        holds="the 25 words, a restore height, a seed offset passphrase, and a wallet password",
        tool_does="restores with the offset, which the engine applies to the key it derives",
        chain_says="a wallet on this chain that was paid through that offset",
        check_compares="the same three, for the right offset, a missing offset and a wrong one",
    ),
    Cell(
        id="wallet-password",
        kind=seedformats.LEGACY_KIND,
        holds="the 25 words and a wallet password",
        tool_does="restores, then reopens the restored file with the right password and a wrong one",
        chain_says="the same chain payment as the legacy row",
        check_compares="the address, which the password must not change, and the engine's refusal",
    ),
    Cell(
        id="polyseed-16",
        kind=seedformats.POLYSEED_KIND,
        holds="the 16 words, which carry the wallet birthday themselves",
        tool_does=(
            "restores the same 16 words into a fresh wallet on an engine that reads the format, and "
            "records the engine's refusal when it does not"
        ),
        chain_says="the coinbase outputs this chain paid the address the words derive, read from the daemon",
        check_compares=(
            "the restored address, balance and coinbase history against the chain; or, when the engine "
            "cannot read the format, the refusal and the absence of a wallet file"
        ),
    ),
)


# The two checks an engine that cannot read the format leaves behind. A cell
# whose passing checks are all in here recorded a refusal, and a refusal is not a
# restore: this set is what keeps the label honest.
REFUSAL_CHECKS = frozenset(
    {
        "the_pinned_engine_refuses_a_polyseed_and_says_why",
        "a_refused_polyseed_leaves_no_wallet_behind",
    }
)


def cell_status(cell: Cell, checks: Checks) -> str:
    """What this cell established: a restore, a refusal, or a failure."""

    if not checks.rows or checks.failed:
        return "failed"
    if all(row["check"] in REFUSAL_CHECKS for row in checks.rows):
        return "refusal recorded"
    return "proven" if cell.proves_a_restore else "refusal recorded"


def fingerprint(text: str) -> str:
    """A one-way name for secret material, so a report can name it safely."""

    return hashlib.sha256(b"xzprv matrix fingerprint" + text.encode("utf-8")).hexdigest()[:16]


# -- engine calls ------------------------------------------------------------


def _create(chain: LocalMoneroChain, name: str, password: str = "") -> str:
    _rpc(chain.wallet_port, "create_wallet", {"filename": name, "password": password, "language": "English"})
    return str(_rpc(chain.wallet_port, "get_address")["address"])


def _mnemonic(chain: LocalMoneroChain) -> str:
    return str(_rpc(chain.wallet_port, "query_key", {"key_type": "mnemonic"})["key"])


def _close(chain: LocalMoneroChain) -> None:
    try:
        _rpc(chain.wallet_port, "close_wallet", {})
    except Exception:  # nothing open, or already closed: both are fine here
        pass


def _open(chain: LocalMoneroChain, name: str, password: str = "") -> None:
    _rpc(chain.wallet_port, "open_wallet", {"filename": name, "password": password}, timeout=120)


def _address(chain: LocalMoneroChain) -> str:
    return str(_rpc(chain.wallet_port, "get_address")["address"])


def _balance(chain: LocalMoneroChain) -> dict:
    payload = _rpc(chain.wallet_port, "get_balance", {"account_index": 0})
    return {
        "total": int(payload.get("balance", 0) or 0),
        "unlocked": int(payload.get("unlocked_balance", 0) or 0),
    }


def _incoming_txids(chain: LocalMoneroChain) -> list[str]:
    payload = _rpc(chain.wallet_port, "get_transfers", {"in": True, "pool": False}, timeout=120)
    return [str(row.get("txid", "")) for row in payload.get("in") or []]


def _restore(
    chain: LocalMoneroChain,
    name: str,
    seed: str,
    *,
    password: str = "",
    offset: str | None = None,
    height: int = 1,
) -> dict:
    """Restore a wallet file and read back what the engine derived."""

    params = {
        "filename": name,
        "password": password,
        "seed": seed,
        "restore_height": int(height),
        "language": "English",
    }
    if offset is not None:
        params["seed_offset"] = offset
    try:
        _rpc(chain.wallet_port, "restore_deterministic_wallet", params, timeout=300)
    except Exception as exc:  # the engine refused, and the refusal is the result
        return {"ok": False, "error": str(exc)[:600]}
    _rpc(chain.wallet_port, "refresh", {"start_height": 0}, timeout=300)
    return {
        "ok": True,
        "address": _address(chain),
        "balance": _balance(chain)["total"],
        "txids": _incoming_txids(chain),
    }


def _wallet_files(chain: LocalMoneroChain, name: str) -> list[str]:
    """Wallet files on disk whose name starts with this one.

    Read from the filesystem rather than through the RPC: a refusal is only
    proven to leave nothing behind if the directory agrees.
    """

    return sorted(str(path.name) for path in Path(chain.wallet_dir).glob(f"{name}*"))


def _chain_payment(chain: LocalMoneroChain, txid: str) -> dict:
    """What the daemon says about a payment: its block, its outputs, its fee."""

    facts = chain.find_tx(txid)
    detail = _rpc_plain(
        chain.daemon_port,
        "get_transactions",
        {"txs_hashes": [txid], "decode_as_json": True, "split_transactions": False},
        timeout=60,
    )
    decoded = json.loads((detail.get("txs") or [{}])[0].get("as_json", "{}"))
    outputs = [int(vout.get("amount", 0)) for vout in decoded.get("vout", [])]
    return {
        "txid": txid,
        "height": facts["height"],
        "fee_piconero": facts["fee"],
        "output_amounts_piconero": outputs,
        "amounts_visible_on_chain": bool(facts["amounts_visible"]),
        "amount_is_one_of_the_outputs": AMOUNT in outputs if facts["amounts_visible"] else None,
    }


def _pay(chain: LocalMoneroChain, payer: str, address: str) -> dict:
    """Open the payer, pay the address, mine the block, read the payment back."""

    _open(chain, payer)
    _rpc(chain.wallet_port, "refresh", {"start_height": 0}, timeout=120)
    sent = chain.transfer(address, AMOUNT)
    txid = str(sent["tx_hash"])
    chain.mine(_address(chain), 1)  # the payer mines its own block
    _close(chain)
    return _chain_payment(chain, txid)


def compare(expected: dict, observed: dict) -> tuple[bool, str]:
    """Compare what the chain says a wallet is with what a restore returned.

    The wording is the point. A restore with the wrong offset or a wrong
    passphrase returns a *different valid wallet*, and its balance is zero
    because nobody paid it. Saying "restored, 0 XMR" would read like a lost
    wallet; this says which two wallets are being confused.
    """

    if not observed.get("ok", True):
        return False, f"the engine refused the restore: {observed.get('error', 'no reason given')}"
    if observed["address"] != expected["address"]:
        return False, (
            f"the restored wallet derives address {observed['address']}; the chain paid "
            f"{expected['address']}. Those are two different wallets: this one has "
            f"{observed['balance']} piconero and will never receive the payment, so the seed, the "
            f"offset or the passphrase used here is not the one that wallet was made with"
        )
    if observed["balance"] != expected["balance"]:
        return False, (
            f"the address matches but the balance does not: the chain paid "
            f"{expected['balance']} piconero and the restore reports {observed['balance']}"
        )
    missing = [txid for txid in expected["txids"] if txid not in observed["txids"]]
    if missing:
        return False, (
            f"the address and balance match but the history is missing {len(missing)} transaction "
            f"the chain has: {', '.join(missing)}"
        )
    return True, (
        f"address, balance and transaction ids match what the chain says: "
        f"{expected['address']}, {expected['balance']} piconero, {len(expected['txids'])} transaction"
    )


# -- the cells ---------------------------------------------------------------


def cell_legacy(chain: LocalMoneroChain, payer: str, checks: Checks) -> dict:
    """The legacy 25-word seed: restore it and check it against the chain."""

    source = _create(chain, "legacy-src", FILE_SECRET)
    seed = _mnemonic(chain)
    _close(chain)
    payment = _pay(chain, payer, source)

    observed = _restore(chain, "legacy-restore", seed, password=FILE_SECRET)
    expected = {"address": source, "balance": AMOUNT, "txids": [payment["txid"]]}
    ok, detail = compare(expected, observed)
    checks.record("legacy_seed_restores_the_address_the_chain_paid", ok, detail)
    checks.record(
        "legacy_restore_balance_equals_the_chain_payment",
        observed.get("balance") == AMOUNT,
        f"chain paid {AMOUNT} piconero, restore reports {observed.get('balance')}",
    )
    checks.record(
        "legacy_restore_names_the_chain_transaction",
        payment["txid"] in (observed.get("txids") or []),
        f"chain transaction {payment['txid']} at height {payment['height']}; "
        f"restore history {observed.get('txids')}",
    )

    # The negative control: the same comparison with an expectation one piconero
    # too high must fail. Without this, a green run proves only that a function
    # returns True.
    strict = {"address": source, "balance": AMOUNT + 1, "txids": [payment["txid"]]}
    strict_ok, strict_detail = compare(strict, observed)
    checks.record(
        "the_comparison_can_fail",
        not strict_ok and "balance" in strict_detail,
        f"expectation {AMOUNT + 1} against {observed.get('balance')} was reported as: {strict_detail}",
    )

    # The wallet password is file encryption, not seed material.
    other = _restore(chain, "legacy-restore-other-password", seed, password=OTHER_FILE_SECRET)
    checks.record(
        "a_wallet_password_does_not_change_the_restored_wallet",
        other.get("address") == source,
        f"restored under a second file password, address {other.get('address')} against {source}",
    )
    _close(chain)
    refusal = ""
    try:
        _open(chain, "legacy-restore", OTHER_FILE_SECRET)
    except Exception as exc:
        refusal = str(exc)[:300]
    checks.record(
        "a_wrong_wallet_password_is_refused_by_the_engine",
        bool(refusal),
        refusal or "the engine opened the file with the wrong password",
    )
    if not refusal:
        _close(chain)

    return {
        "seed_words": len(seed.split()),
        "seed_fingerprint": fingerprint(seed),
        "payment": payment,
        "restored": {key: observed.get(key) for key in ("address", "balance", "txids", "error")},
    }


def cell_offset(chain: LocalMoneroChain, payer: str, checks: Checks) -> dict:
    """The seed offset: the case that restores to the wrong wallet most quietly."""

    base = _create(chain, "offset-base", FILE_SECRET)
    seed = _mnemonic(chain)
    _close(chain)

    with_offset = _restore(chain, "offset-src", seed, password=FILE_SECRET, offset=SEED_OFFSET)
    if not with_offset.get("ok"):
        raise MatrixError(f"the offset wallet could not be created: {with_offset.get('error')}")
    checks.record(
        "a_seed_offset_changes_the_wallet_it_derives",
        with_offset["address"] != base,
        f"same seed, no offset {base}; with offset {with_offset['address']}",
    )
    offset_address = with_offset["address"]
    _close(chain)
    payment = _pay(chain, payer, offset_address)

    right = _restore(chain, "offset-right", seed, password=FILE_SECRET, offset=SEED_OFFSET)
    expected = {"address": offset_address, "balance": AMOUNT, "txids": [payment["txid"]]}
    ok, detail = compare(expected, right)
    checks.record("offset_restore_matches_the_chain", ok, detail)

    missing = _restore(chain, "offset-missing", seed, password=FILE_SECRET)
    missing_ok, missing_detail = compare(expected, missing)
    checks.record(
        "a_missing_offset_is_reported_as_a_different_wallet",
        not missing_ok and offset_address in missing_detail and (missing.get("address") or "") in missing_detail,
        missing_detail,
    )

    wrong = _restore(chain, "offset-wrong", seed, password=FILE_SECRET, offset=WRONG_OFFSET)
    wrong_ok, wrong_detail = compare(expected, wrong)
    checks.record(
        "a_wrong_offset_is_reported_as_a_different_wallet",
        not wrong_ok and offset_address in wrong_detail,
        wrong_detail,
    )

    return {
        "seed_words": len(seed.split()),
        "seed_fingerprint": fingerprint(seed),
        "offset_fingerprint": fingerprint(SEED_OFFSET),
        "address_without_offset": base,
        "address_with_offset": offset_address,
        "payment": payment,
        "restored_with_offset": {key: right.get(key) for key in ("address", "balance", "txids")},
        "restored_without_offset": {
            key: missing.get(key) for key in ("address", "balance", "txids", "error")
        },
        "restored_with_wrong_offset": {
            key: wrong.get(key) for key in ("address", "balance", "txids", "error")
        },
    }


def cell_polyseed(chain, checks: Checks, *, blocks: int = POLYSEED_BLOCKS) -> dict:
    """The polyseed: a checked restore when the engine reads the format, a refusal when it does not.

    ``chain`` is anything that offers the two RPC ports, the wallet directory, a
    way to mine to an address and the coinbase the daemon reports: the stagenet
    harness in ``run`` here, and a regtest node in
    ``scripts/polyseed_matrix_cell.py``, which is how a build of monero master is
    made to fill this cell.

    The phrase is the published vector, so nothing here is anyone's wallet. It is
    restored first into a wallet this cell then mines to, and second into a fresh
    wallet that is compared with what the daemon says the chain paid. That order
    is what makes the second restore a restore: the address it derives is the one
    the chain paid, and the balance and history are read from the blocks this cell
    mined rather than from the wallet that mined them.

    An engine that cannot read the format stops at the first restore. Its refusal
    is recorded with the error the engine gave, and the wallet directory is read
    to show that no wallet was left behind under the name that was asked for.
    """

    reading = seedformats.read_polyseed(POLYSEED_VECTOR)
    detail: dict = {
        "phrase_source": "tevador/polyseed tests/tests.c g_phrase_en1 (published test vector)",
        "engine_reads_polyseed": False,
        "engine_refusal": "",
        "offline_reading": {
            "birthday_index": reading.birthday_index,
            "birthday_month": reading.birthday_month,
            "features": reading.features,
            "encrypted": reading.encrypted,
            "secret_fingerprint": reading.secret_fingerprint,
        },
    }

    _close(chain)
    source = _restore(chain, "polyseed-source", POLYSEED_VECTOR, height=1)
    if not source.get("ok"):
        refusal = str(source.get("error", ""))[:600]
        detail["engine_refusal"] = refusal
        checks.record(
            "the_pinned_engine_refuses_a_polyseed_and_says_why",
            bool(refusal) and "word" in refusal.lower(),
            refusal or "the engine accepted a 16-word polyseed phrase",
        )
        present = _wallet_files(chain, "polyseed-source")
        checks.record(
            "a_refused_polyseed_leaves_no_wallet_behind",
            not present,
            f"files matching polyseed-source* in the wallet directory: {present}",
        )
        detail["wallet_file_left_behind"] = present
        return detail

    detail["engine_reads_polyseed"] = True
    source_address = source["address"]
    checks.record(
        "polyseed_engine_reads_the_format",
        True,
        f"the engine restored the published 16-word vector to {source_address}",
    )

    # Mine to the wallet the phrase derives, then read the coinbase from the
    # daemon. The blocks mined before this cell belong to another wallet, so the
    # expectation is the coinbase above the tip this cell found, not the chain's
    # whole history: summing everything would compare the restore against
    # someone else's money and call it a pass.
    tip_before = chain.chain_facts().tip
    chain.mine(source_address, blocks)
    facts = chain.chain_facts()
    paid = [row for row in facts.coinbase if int(row["height"]) > tip_before]
    expected = {
        "address": source_address,
        "balance": sum(int(row["amount"]) for row in paid),
        "txids": [str(row["txid"]) for row in paid if row.get("txid")],
    }

    _close(chain)
    restored = _restore(chain, "polyseed-restore", POLYSEED_VECTOR, height=1)
    ok, detail_text = compare(expected, restored)
    checks.record("polyseed_restore_returns_the_address_the_chain_paid", ok, detail_text)
    checks.record(
        "polyseed_restore_balance_equals_the_chain_coinbase",
        restored.get("balance") == expected["balance"],
        f"the chain paid {expected['balance']} piconero in {len(paid)} coinbase outputs at heights "
        f"{tip_before + 1} to {facts.tip}, restore reports {restored.get('balance')}",
    )
    missing = [txid for txid in expected["txids"] if txid not in (restored.get("txids") or [])]
    checks.record(
        "polyseed_restore_names_the_coinbase_transactions",
        bool(expected["txids"]) and not missing,
        f"the chain has {len(expected['txids'])} coinbase transactions above height {tip_before}; "
        f"restore history carries {len(restored.get('txids') or [])} and is missing {len(missing)}",
    )

    # The negative control: the same comparison with an expectation one piconero
    # too high must fail, so a green cell is not a function that returns True.
    strict = dict(expected, balance=expected["balance"] + 1)
    strict_ok, strict_detail = compare(strict, restored)
    checks.record(
        "the_polyseed_comparison_can_fail",
        not strict_ok and "balance" in strict_detail,
        f"expectation {expected['balance'] + 1} against {restored.get('balance')} was reported as: "
        f"{strict_detail}",
    )

    # The phrase carries the birthday, so the restore needs no height from the
    # user. Only the address is compared here: how far a scan reaches on a chain
    # this young is the chain's business, and the address is the wallet.
    _close(chain)
    birthday = _restore(chain, "polyseed-birthday", POLYSEED_VECTOR, height=0)
    checks.record(
        "polyseed_restore_needs_no_height_from_the_user",
        bool(birthday.get("ok")) and birthday.get("address") == source_address,
        f"restored with restore_height 0, address {birthday.get('address')} against {source_address}",
    )

    detail.update(
        {
            "blocks_mined_for_this_cell": len(paid),
            "coinbase_piconero": expected["balance"],
            "coinbase_transactions": len(expected["txids"]),
            "restored": {key: restored.get(key) for key in ("address", "balance", "txids", "error")},
        }
    )
    return detail


# -- the run -----------------------------------------------------------------


def run(
    monero_bin: str | Path,
    *,
    workdir: str | Path | None = None,
    blocks: int = BLOCKS_BEFORE_PAYMENT,
    polyseed_blocks: int = POLYSEED_BLOCKS,
    note: Callable[[str], None] | None = None,
) -> dict:
    """Run every cell that this chain and this engine can exercise."""

    say = note or (lambda _line: None)
    started = time.time()
    report: dict = {
        "run": "restore matrix",
        "when": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "network": "stagenet",
        "offline": True,
        "cells": [],
        "unproven": [],
    }
    with LocalMoneroChain(monero_bin, workdir=workdir, network="stagenet") as chain:
        say("chain up")
        payer_address = _create(chain, "payer")
        chain.mine(payer_address, blocks)  # the payer mines while it is the open wallet
        _close(chain)
        info = _rpc(chain.daemon_port, "get_info")
        report["daemon"] = {
            "version": str(info.get("version", "")),
            "nettype": str(info.get("nettype", "")),
            "peers": 0,
        }
        report["wallet_rpc"] = str(_rpc(chain.wallet_port, "get_version").get("version", ""))
        report["chain"] = {"blocks_mined": blocks, "tip": int(info["height"]) - 1}

        legacy_checks = Checks()
        say("cell legacy-25")
        legacy_detail = cell_legacy(chain, "payer", legacy_checks)
        report["cells"].append(_cell_report(CELLS[0], legacy_checks, legacy_detail))

        password_checks = Checks(
            rows=[
                row
                for row in legacy_checks.rows
                if row["check"]
                in {
                    "a_wallet_password_does_not_change_the_restored_wallet",
                    "a_wrong_wallet_password_is_refused_by_the_engine",
                }
            ]
        )
        report["cells"].append(
            _cell_report(
                CELLS[2],
                password_checks,
                {"note": "these checks share the chain payment made for the legacy-25 row"},
            )
        )

        offset_checks = Checks()
        say("cell seed-offset")
        offset_detail = cell_offset(chain, "payer", offset_checks)
        report["cells"].append(_cell_report(CELLS[1], offset_checks, offset_detail))

        polyseed_checks = Checks()
        say("cell polyseed-16")
        polyseed_detail = cell_polyseed(chain, polyseed_checks, blocks=polyseed_blocks)
        polyseed_report = _cell_report(CELLS[3], polyseed_checks, polyseed_detail)
        report["cells"].append(polyseed_report)
        report["unproven"] = unproven_parts(
            polyseed_restore_proven=polyseed_report["status"] == "proven"
        )

    report["elapsed_seconds"] = round(time.time() - started, 1)
    passed = sum(len([row for row in cell["checks"] if row["ok"]]) for cell in report["cells"])
    total = sum(len(cell["checks"]) for cell in report["cells"])
    report["summary"] = {
        "checks_passed": passed,
        "checks_run": total,
        "cells_proven": sum(1 for cell in report["cells"] if cell["status"] == "proven"),
        "cells_total": len(report["cells"]),
        "unproven_parts": len(report["unproven"]),
    }
    report["status"] = "pass" if passed == total and total else "fail"
    return report


def _cell_report(cell: Cell, checks: Checks, detail: dict) -> dict:
    status = cell_status(cell, checks)
    return {
        "id": cell.id,
        "kind": cell.kind,
        "holds": cell.holds,
        "tool_does": cell.tool_does,
        "chain_says": cell.chain_says,
        "check_compares": cell.check_compares,
        "status": status,
        "checks": checks.as_list(),
        "detail": detail,
    }


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="XZprv restore matrix, on a throwaway local chain")
    parser.add_argument("--monero-bin", default=os.environ.get("XZPRV_MONERO_BIN", ""))
    parser.add_argument("--blocks", type=int, default=BLOCKS_BEFORE_PAYMENT)
    parser.add_argument("--json-out", default="")
    parser.add_argument("--workdir", default="")
    args = parser.parse_args(argv)
    if not args.monero_bin:
        print("set XZPRV_MONERO_BIN to the directory holding monerod and monero-wallet-rpc")
        return 2
    report = run(
        args.monero_bin,
        workdir=args.workdir or None,
        blocks=args.blocks,
        note=lambda line: print(f"  {line}", file=sys.stderr),
    )
    text = json.dumps(report, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
        print(f"written to {args.json_out}")
    else:
        print(text)
    for cell in report["cells"]:
        print(f"{cell['id']:<16} {cell['status']}", file=sys.stderr)
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    import sys

    raise SystemExit(main())
