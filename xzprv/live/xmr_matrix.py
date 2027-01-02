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
stagenet node with no peers.

The polyseed cell takes the address it expects from an *independent decoder* when
one is supplied, and mines and compares against that. Without one it falls back
to the engine's own reading of the same phrase, which proves the engine is
consistent with itself and says nothing about whether the words derive that
address: the 2 Jan audit found exactly that defect in the other three cells, and
the report says which of the two shapes it took (``expected_address_source``) so
a reader is never left to assume the stronger one (see ``docs/restore-matrix.md``).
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

# Monero's own functional test pins this phrase to this address, and it is the
# strongest expectation side available: upstream CI asserts the address, so a
# wrong derivation cannot produce it, and it is neither this build nor our
# harness nor the format's author (monero tests/functional_tests/wallet.py:108-110
# at the commit the CI job builds; the passphrase variant is at :558-567, the same
# 16 words with seed_passphrase "abc" restoring to 49Pem...). The cell restores
# this phrase; the tevador vector stays for the stagenet matrix run, whose
# addresses carry the stagenet prefix.
POLYSEED_CELL_PHRASE = (
    "pulse tone truth head invite orphan sock wet crumble oven price corn pilot antenna luxury strategy"
)
POLYSEED_CELL_ADDRESS_MAINNET = (
    "455jFA8HBVzH6nMt2AnNXGR77VR3BypYJXYiYCRkHmTY6XtqebWpu9RhA8gv6q68fC9cuSg2NUX49Wtgtr9Az5ynGgogCzt"
)
POLYSEED_CELL_PASSPHRASE = "abc"
POLYSEED_CELL_PASSPHRASE_ADDRESS_MAINNET = (
    "49PemLZHxP1hCUsbcRZVrAJWBjn7dYi9UQGEqTVAo3hWY1a8PD14Mdcf2fNC5QN3iM6XahTc9qdMi2W3i75C2KU5B7ZDiqn"
)
POLYSEED_CELL_REFERENCE: dict = {
    "address": POLYSEED_CELL_ADDRESS_MAINNET,
    # The same wallet, three network forms. The strings differ in front of an
    # identical body, so a prefix difference is a network fact and not a
    # derivation defect; the stagenet and testnet forms were produced by the
    # polyseed decoder in scripts/polyseed_decode.py from the same phrase.
    "addresses": {
        "mainnet": POLYSEED_CELL_ADDRESS_MAINNET,
        "stagenet": (
            "55HmL13Eq76H6nMt2AnNXGR77VR3BypYJXYiYCRkHmTY6XtqebWpu9RhA8gv6q68fC9cuSg2NUX49Wtgtr9Az5ynGmnXkWg"
        ),
        "testnet": (
            "9vdGjQnYTs6H6nMt2AnNXGR77VR3BypYJXYiYCRkHmTY6XtqebWpu9RhA8gv6q68fC9cuSg2NUX49Wtgtr9Az5ynGmoohjs"
        ),
    },
    "name": "monero's functional test (tests/functional_tests/wallet.py:108-110)",
    "kind": "upstream-published",
    # The keys behind that address, printed by scripts/polyseed_decode.py for the
    # same phrase. The address is the key material with a network byte in front
    # and a checksum behind, so recording both lets a reader check the string
    # against the keys without trusting either this module or a base58 decoder.
    "key_material": {
        "spend_public_key": "5b46d1c16333096040f694b6023ec7901ddbd7ad2e9553b6a0a83e508414a321",
        "view_public_key": "13db01bb1566e0f015f3f56e27fc4b3387a4da95e25156b2b526f2d3d969a58b",
        "birthday_utc": "2026-07-02T23:09:36Z",
        "derived_by": "scripts/polyseed_decode.py, which is validated against monero-python and against a mainnet address from monero's own tests",
    },
    "validated_against": {
        "vector": "monero tests/functional_tests/wallet.py:108 (pulse tone truth ...)",
        "address_assertion": "monero tests/functional_tests/wallet.py:110",
        "passphrase_variant": (
            "monero tests/functional_tests/wallet.py:558-567: the same 16 words with seed_passphrase "
            "abc restore to 49Pem... and read back as a polyseed, unencrypted, birthday 1783033776"
        ),
        "corroboration": (
            "reproduced against the vendored polyseed at 91b0a954 by our own harness: decode, birthday "
            "1783033776, spend key 65074f82f608601d9cd8f470b4cb5bc7609ac3bcd4bd6385a0ff3c6f8718539e, "
            "and the address byte-identical"
        ),
        "what_it_does_not_prove": (
            "the unit test in tests/unit_tests/mnemonics.cpp:334-342 only asserts that a 16-word phrase "
            "parses as a polyseed; the derivation is pinned by the functional test, not by that"
        ),
    },
}

# The address the published vector derives, from a derivation that is not this
# engine and is not computed by it. The reference build checked the
# phrase-to-secret step against tevador's published secret for this phrase and
# the secret-to-address step against monero-python, so the cell can compare the
# engine with something other than itself. A fakechain wallet uses the mainnet
# address configuration, which is why the mainnet form is the one compared here.
POLYSEED_VECTOR_ADDRESS_MAINNET = (
    "47AjPj7DVPQVGGXJXbbTMZWcKQDejGHYZChVkeujy8qPLjKkgdsxge4DzvkRMgU4sDUigGLuBN9stKBMowhuXH2HJHWAuRf"
)
POLYSEED_VECTOR_REFERENCE: dict = {
    "address": POLYSEED_VECTOR_ADDRESS_MAINNET,
    # A fakechain wallet uses the mainnet address configuration, a stagenet run
    # uses the stagenet one; the same wallet, three prefixes.
    "addresses": {
        "mainnet": POLYSEED_VECTOR_ADDRESS_MAINNET,
        "stagenet": (
            "57NmUa2B8zWVGGXJXbbTMZWcKQDejGHYZChVkeujy8qPLjKkgdsxge4DzvkRMgU4sDUigGLuBN9stKBMowhuXH2HJHWgu2N"
        ),
        "testnet": (
            "9xiGsymUmkWVGGXJXbbTMZWcKQDejGHYZChVkeujy8qPLjKkgdsxge4DzvkRMgU4sDUigGLuBN9stKBMowhuXH2HJJLpcoP"
        ),
    },
    "name": "the reference build's independent derivation",
    "kind": "reference-derivation",
    "validated_against": {
        "vector": "tevador/polyseed tests/tests.c g_phrase_en1",
        "secret": "the published 19-byte secret for g_phrase_en1 (tests/data/restore-matrix-vectors.json, tevador-en1)",
        "phrase_to_secret": "matches tevador's published s_m in the Jamtis-383 gist byte for byte",
        "secret_to_address": "agrees 6/6 with monero-python 1.1.1 and re-encodes a real mainnet address from monero's own tests",
    },
}
# What an engine's refusal of a 16-word phrase has to say to count as a refusal
# of the format. Anything else - a timeout, a dead RPC, a missing wallet file -
# is a broken run, and recording it as a refusal would turn a failure into a
# proven behaviour.
POLYSEED_REFUSAL_SIGNATURES = (
    "word list failed verification",
    "not a valid polyseed",
    "polyseed",
)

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
    "polyseed_decoder_derives_the_address_the_engine_restores": (
        "a decoder that is not this engine derives the same address from the 16 words that the engine "
        "restores, so the address the chain pays is not the engine grading its own reading of the phrase"
    ),
    "polyseed_restore_returns_the_address_the_chain_paid": (
        "the 16 words, restored into a fresh wallet, derive the address the independent decoder names "
        "and the chain paid, whose coinbase the daemon reports as one-time outputs that address's keys "
        "can spend rather than as an address written into a block"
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
    "polyseed_cell_mined_the_blocks_it_expects": (
        "the daemon shows exactly the blocks this cell mined, each paying the block reward, so an "
        "empty or partly read chain cannot be compared against itself and called a pass"
    ),
    "polyseed_restore_at_a_later_height_excludes_the_earlier_blocks": (
        "a restore started at a height above the first blocks this cell mined reports only the coinbase "
        "above that height, so the restore height is load-bearing and not ignored"
    ),
    "a_legacy_restore_succeeds_in_the_same_process": (
        "a 25-word seed the engine itself produced restores in the same process, so a refusal recorded "
        "for the 16 words is about the format and not about a broken engine or a dead RPC"
    ),
    "the_legacy_cell_restores_a_25_word_seed": (
        "the seed the legacy cell restores is 25 words and is not a polyseed, so the row cannot be "
        "filled by an engine that hands out polyseeds"
    ),
    "the_chain_shows_the_amount_it_paid": (
        "the amount the cell paid is one of the outputs the daemon shows in the transaction, so the "
        "expected balance is read from the chain and not only from the number the cell chose"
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


# Which side produced the fact a check rests on. A check whose two sides are the
# engine is not evidence about the words, whatever it says, so the evidence file
# counts checks by side instead of publishing one ratio. Only the sides that are
# not the engine can make a cell proven.
POLYSEED_CHECK_SIDES: dict[str, str] = {
    "polyseed_decoder_derives_the_address_the_engine_restores": "independent",
    "polyseed_restore_returns_the_address_the_chain_paid": "independent",
    "polyseed_restore_balance_equals_the_chain_coinbase": "daemon",
    "polyseed_restore_names_the_coinbase_transactions": "daemon",
    "the_polyseed_comparison_can_fail": "engine_internal",
    "polyseed_restore_needs_no_height_from_the_user": "engine_internal",
    "polyseed_cell_mined_the_blocks_it_expects": "daemon",
    "polyseed_restore_at_a_later_height_excludes_the_earlier_blocks": "daemon",
    "a_legacy_restore_succeeds_in_the_same_process": "engine_internal",
    "the_legacy_cell_restores_a_25_word_seed": "engine_internal",
    "the_chain_shows_the_amount_it_paid": "daemon",
    "the_pinned_engine_refuses_a_polyseed_and_says_why": "engine_internal",
    "a_refused_polyseed_leaves_no_wallet_behind": "engine_internal",
}
REQUIRED_SIDES = frozenset({"independent", "daemon"})


# The controls: things that have to be seen failing, in the pipeline itself, for
# a passing check to mean anything. A comparison that never fails is not a
# comparison, and a wallet that reports zero because it was never refreshed is
# not a wallet that has no money.
CONTROL_DESCRIPTIONS: dict[str, str] = {
    "the_address_comparison_fails_on_an_address_alone": (
        "an expectation whose address alone is another wallet is reported as a failure, so the address "
        "half of the comparison is load-bearing"
    ),
    "the_balance_comparison_fails_on_a_balance_alone": (
        "an expectation whose balance alone is one piconero too high is reported as a failure, so the "
        "balance half is load-bearing"
    ),
    "the_history_comparison_fails_on_a_transaction_alone": (
        "an expectation naming one transaction the restore does not have is reported as a failure, so "
        "the history half is load-bearing"
    ),
    "a_decoy_wallet_on_the_same_chain_reports_no_coinbase": (
        "a wallet created on the same chain that is not the one the words derive reports zero, so the "
        "coinbase this cell mined is not visible to every wallet on the node"
    ),
    "an_unrefreshed_restore_reports_zero_and_the_real_balance_after_refresh": (
        "a restored wallet that has not been refreshed reports zero and reports the coinbase after a "
        "refresh, so a zero balance is not read as a lost wallet"
    ),
    "a_restore_started_above_the_mined_heights_reports_zero": (
        "a restore that starts above the heights this cell mined reports zero while deriving the right "
        "address, so a wrong restore height is a visible failure and not a silent empty wallet"
    ),
    "a_changed_word_does_not_restore_the_funded_wallet": (
        "the phrase with one word changed does not land in the funded wallet: the engine refuses it, or "
        "it derives something else, and either way the cell says so"
    ),
    "a_wrong_passphrase_restores_a_valid_wallet_that_is_not_the_funded_one": (
        "a passphrase nobody used restores a valid wallet that is not the funded one, which is the case "
        "a wallet cannot detect for itself"
    ),
}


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


@dataclass
class Controls:
    """The things a run has to see failing before its passes mean anything.

    A check that cannot fail is not a check. Each control here is a case the
    pipeline must reject, recorded with the message it actually produced, so a
    reader can see the comparison bite rather than trust that it would.
    """

    rows: list[dict] = field(default_factory=list)

    def must_fail(self, name: str, observed_failed: bool, observed: str) -> bool:
        if name not in CONTROL_DESCRIPTIONS:
            raise MatrixError(f"control {name!r} has no description in CONTROL_DESCRIPTIONS")
        self.rows.append(
            {
                "control": name,
                "must_fail": True,
                "observed_failed": bool(observed_failed),
                "observed": str(observed)[:600],
                "detail": CONTROL_DESCRIPTIONS[name],
            }
        )
        return bool(observed_failed)

    @property
    def unobserved(self) -> list[str]:
        return [row["control"] for row in self.rows if not row["observed_failed"]]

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
    # The label comes from the checks that actually ran and from the set they
    # form (`cell_status`, CELL_CHECK_SETS, REFUSAL_CHECK_SETS below). A cell
    # whose only passing checks are refusals is `refusal recorded`, and a cell
    # whose expectation came from its own engine is `engine self-consistent` -
    # neither is `proven`, whatever this flag says.
    proves_a_restore: bool = True
    # True when the address this cell compares against was derived by the engine
    # under test. The offset cell is the one: the offset is applied by the engine,
    # nothing independent derives the offset wallet yet, so its checks show the
    # engine agrees with itself about the offset and not that it applied it
    # correctly.
    self_consistent_only: bool = False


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
        self_consistent_only=True,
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
        chain_says=(
            "the coinbase outputs this chain paid to the address the words derive, read from the "
            "daemon: one-time outputs that address's keys can spend, not an address a block names"
        ),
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

# The names each cell's shape records, exactly. A cell that runs fewer checks than
# its shape says is a failed report: "proven" has to mean the whole set ran and
# passed, not whichever subset happened to run.
CELL_CHECK_SETS: dict[str, frozenset[str]] = {
    "legacy-25": frozenset(
        {
            "legacy_seed_restores_the_address_the_chain_paid",
            "legacy_restore_balance_equals_the_chain_payment",
            "legacy_restore_names_the_chain_transaction",
            "the_comparison_can_fail",
            "a_wallet_password_does_not_change_the_restored_wallet",
            "a_wrong_wallet_password_is_refused_by_the_engine",
            "the_legacy_cell_restores_a_25_word_seed",
            "the_chain_shows_the_amount_it_paid",
        }
    ),
    "seed-offset": frozenset(
        {
            "a_seed_offset_changes_the_wallet_it_derives",
            "offset_restore_matches_the_chain",
            "a_missing_offset_is_reported_as_a_different_wallet",
            "a_wrong_offset_is_reported_as_a_different_wallet",
        }
    ),
    # The wallet-password cell re-uses two of the legacy cell's rows: it adds a
    # second password, not a second piece of evidence.
    "wallet-password": frozenset(
        {
            "a_wallet_password_does_not_change_the_restored_wallet",
            "a_wrong_wallet_password_is_refused_by_the_engine",
        }
    ),
    "polyseed-16": frozenset(
        {
            "polyseed_decoder_derives_the_address_the_engine_restores",
            "polyseed_restore_returns_the_address_the_chain_paid",
            "polyseed_restore_balance_equals_the_chain_coinbase",
            "polyseed_restore_names_the_coinbase_transactions",
            "the_polyseed_comparison_can_fail",
            "polyseed_restore_needs_no_height_from_the_user",
            "polyseed_cell_mined_the_blocks_it_expects",
            "polyseed_restore_at_a_later_height_excludes_the_earlier_blocks",
        }
    ),
}
REFUSAL_CHECK_SETS: dict[str, frozenset[str]] = {
    "polyseed-16": frozenset(
        {
            "the_pinned_engine_refuses_a_polyseed_and_says_why",
            "a_refused_polyseed_leaves_no_wallet_behind",
            "a_legacy_restore_succeeds_in_the_same_process",
        }
    )
}


def cell_status(cell: Cell, checks: Checks) -> str:
    """What this cell established: a restore, a refusal, or a failure.

    The label comes from the checks that ran, and from the *set* of them: a cell
    whose recorded names are not exactly the names its shape is supposed to
    record is a failed report, not a smaller proof. Otherwise a cell that stopped
    recording two of its checks would still be called proven.
    """

    names = [row["check"] for row in checks.rows]
    if not names or checks.failed:
        return "failed"
    if set(names) == REFUSAL_CHECK_SETS.get(cell.id):
        return "refusal recorded"
    if set(names) != CELL_CHECK_SETS[cell.id]:
        return "failed"
    if cell.self_consistent_only:
        return "engine self-consistent"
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
    # Refresh from the height this restore was given, not from zero: refreshing
    # from zero scans the whole chain whatever the restore height said, which
    # would make the height - and a polyseed birthday - impossible to observe.
    # The floor is 1 because a refresh from block 0 answers "Unexpected hashchain
    # size" on a fakechain (monero master, a9f6afe1), and a wallet restored with
    # no height still has its birthday-derived restore height of its own.
    _rpc(chain.wallet_port, "refresh", {"start_height": max(int(height), 1)}, timeout=300)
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
    # The seed this row claims to restore has to be the kind of seed it claims:
    # an engine whose create_wallet hands out a polyseed would otherwise fill the
    # legacy row with a polyseed restore and stay green.
    checks.record(
        "the_legacy_cell_restores_a_25_word_seed",
        len(seed.split()) == 25 and seedformats.classify(seed) == seedformats.LEGACY_KIND,
        f"the engine's own seed is {len(seed.split())} words and reads as {seedformats.classify(seed)}",
    )
    # The expected balance has to come from the chain as well as from the number
    # this cell chose to send. On a chain that hides amounts there is nothing to
    # compare, and that is said out loud rather than passed over.
    checks.record(
        "the_chain_shows_the_amount_it_paid",
        payment.get("amount_is_one_of_the_outputs") is True,
        f"the daemon's outputs for {payment['txid']} are {payment.get('output_amounts_piconero')} and "
        f"the amount sent was {AMOUNT}; amounts visible on this chain: "
        f"{payment.get('amounts_visible_on_chain')}",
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


def cell_polyseed(
    chain,
    checks: Checks,
    *,
    blocks: int = POLYSEED_BLOCKS,
    phrase: str = POLYSEED_CELL_PHRASE,
    decoder: dict | None = None,
    controls: Controls | None = None,
) -> dict:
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

    ``decoder`` is a reading of the same 16 words by something that is not this
    engine: ``{"address": ..., "name": ...}``, from ``scripts/polyseed_decode.py``
    when that exists. Given one, the address the chain is paid is the decoder's,
    not the engine's, and a check requires the two to agree. Given none, the cell
    still runs and still compares, and the report says the expectation is the
    engine's own reading, which is not a proof that the words derive that address.

    ``controls`` collects the cases the pipeline has to reject: a changed word, a
    passphrase nobody used, a decoy wallet, an unrefreshed restore, a restore
    started above the mined heights, and one-field perturbations of the address,
    the balance and the history. They are recorded with the message they produced,
    not with a claim that they would fail.
    """

    reading = seedformats.read_polyseed(phrase)
    detail: dict = {
        "phrase_id": "monero-functional-wallet-py" if phrase == POLYSEED_CELL_PHRASE else "tevador-en1",
        "phrase_source": (
            "monero tests/functional_tests/wallet.py:108-110 (the phrase upstream CI pins to an address)"
            if phrase == POLYSEED_CELL_PHRASE
            else "tevador/polyseed tests/tests.c g_phrase_en1 (published test vector)"
        ),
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
    source = _restore(chain, "polyseed-source", phrase, height=1)
    if not source.get("ok"):
        refusal = str(source.get("error", ""))[:600]
        detail["engine_refusal"] = refusal
        # A refusal only counts as a refusal if the engine is alive and its words
        # are about the format. A dead RPC, a timeout or a missing wallet file
        # also arrives here as an exception, and recording one of those as the
        # engine refusing polyseed would turn a broken run into a proven
        # behaviour. So: the same process restores a 25-word seed it produced
        # itself, first.
        _close(chain)
        probe_address = _create(chain, "legacy-probe")
        probe_seed = _mnemonic(chain)
        _close(chain)
        probe = _restore(chain, "legacy-probe-restore", probe_seed, height=1)
        checks.record(
            "a_legacy_restore_succeeds_in_the_same_process",
            bool(probe.get("ok")) and probe.get("address") == probe_address,
            f"the engine produced a 25-word seed and restored it to {probe.get('address')} against "
            f"{probe_address}; its own error was {probe.get('error') or 'none'}",
        )
        words_it_used = [signature for signature in POLYSEED_REFUSAL_SIGNATURES if signature in refusal.lower()]
        checks.record(
            "the_pinned_engine_refuses_a_polyseed_and_says_why",
            bool(refusal) and bool(words_it_used),
            f"{refusal or 'the engine accepted a 16-word polyseed phrase'} "
            f"(matched {words_it_used or 'none of the format signatures'})",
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
    # An observation, not a check: it is set true by the call that succeeded, so
    # a check for it would only restate its own precondition.
    detail["observations"] = {
        "the_engine_restored_the_16_words": True,
        "engine_derived_address": source_address,
        "engine_refusal": "",
    }

    # Where the expectation comes from is the whole question. An engine compared
    # with its own earlier reading of the same phrase is consistent, and that is
    # all: it would pass just as well if the format were misread the same way
    # twice. Given a decoder, the address the chain is paid is the decoder's, and
    # the engine has to reach it too.
    if decoder is None:
        expected_address = source_address
        detail["decoder"] = None
        detail["expected_address_source"] = (
            "the engine's own reading of the same phrase: this run shows the engine is consistent "
            "with itself and does not show that the 16 words derive this address"
        )
    else:
        decoder_name = str(decoder.get("name", "an independent decoder"))
        published = decoder.get("addresses") or {}
        forms = {str(value): key for key, value in published.items()}
        if forms:
            # One wallet, one address per network: the key material is identical
            # and only the prefix byte differs, so comparing the strings alone
            # would report a network difference as a derivation defect. The
            # engine's own reading says which form this chain uses, and the check
            # is that it is one of the published forms - the wallet is what is
            # being compared, not the byte in front of it.
            form = forms.get(source_address, "")
            agrees = bool(form)
            expected_address = source_address if agrees else str(decoder["address"])
            detail["network_form"] = form or "not one of the published forms"
            detail["published_forms"] = dict(sorted(published.items()))
        else:
            expected_address = str(decoder["address"])
            agrees = expected_address == source_address
        detail["decoder_agreement"] = (
            "the engine's address is one of the published forms of the wallet the decoder names"
            if forms and agrees
            else "the engine's address is compared with the decoder's string"
        )
        agrees = expected_address == source_address
        checks.record(
            "polyseed_decoder_derives_the_address_the_engine_restores",
            agrees,
            f"{decoder_name} derives {expected_address} from the same 16 words; the engine restored "
            f"{source_address}",
        )
        detail["decoder"] = {
            "name": decoder_name,
            "kind": str(decoder.get("kind", "decoder")),
            "key_material": decoder.get("key_material"),
            "address": expected_address,
            "validated_against": decoder.get("validated_against"),
            "agrees_with_the_engine": agrees,
        }
        detail["expected_address_source"] = (
            f"the independent decoder ({decoder_name}), not the engine: the chain is paid at the "
            "address that decoder names"
        )

    # Mine to the wallet the phrase derives, then read the coinbase from the
    # daemon. The blocks mined before this cell belong to another wallet, so the
    # expectation is the coinbase above the tip this cell found, not the chain's
    # whole history: summing everything would compare the restore against
    # someone else's money and call it a pass.
    tip_before = chain.chain_facts().tip
    chain.mine(expected_address, blocks)
    facts = chain.chain_facts()
    paid = [row for row in facts.coinbase if int(row["height"]) > tip_before]
    expected = {
        "address": expected_address,
        "balance": sum(int(row["amount"]) for row in paid),
        "txids": [str(row["txid"]) for row in paid if row.get("txid")],
    }
    # An empty chain would compare 0 against 0 and call it a pass. The cell asks
    # for a number of blocks; the daemon has to show that number, each paying the
    # same reward, before the sum means anything.
    reward = int(paid[0]["amount"]) if paid else 0
    amounts = [int(row["amount"]) for row in paid]
    # The block reward is not constant: emission falls by a fraction of a piconero
    # per block, so 20 blocks of a fakechain differ in the last few digits. The
    # guard is that the count is what the cell asked for and that every block paid
    # something close to the first one - not that they are identical.
    spread = (max(amounts) - min(amounts)) if amounts else 0
    checks.record(
        "polyseed_cell_mined_the_blocks_it_expects",
        len(paid) == blocks and reward > 0 and spread <= max(reward // 1000, 1) and expected["balance"] == sum(amounts),
        f"the daemon shows {len(paid)} coinbase outputs above height {tip_before} summing to "
        f"{expected['balance']} piconero, the first {reward} and the spread between them {spread}; "
        f"the cell asked for {blocks} blocks",
    )

    _close(chain)
    restored = _restore(chain, "polyseed-restore", phrase, height=1)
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
    birthday = _restore(chain, "polyseed-birthday", phrase, height=0)
    checks.record(
        "polyseed_restore_needs_no_height_from_the_user",
        bool(birthday.get("ok")) and birthday.get("address") == source_address,
        f"restored with restore_height 0, address {birthday.get('address')} against {source_address}",
    )

    # The height has to be load-bearing, or the birthday check above proves
    # nothing: a restore started part-way through the blocks this cell mined must
    # report the coinbase above that height and not the whole sum.
    _close(chain)
    later = tip_before + max(1, blocks // 2)
    partial = _restore(chain, "polyseed-later-height", phrase, height=later)
    above_later = sum(int(row["amount"]) for row in paid if int(row["height"]) >= later)
    checks.record(
        "polyseed_restore_at_a_later_height_excludes_the_earlier_blocks",
        bool(partial.get("ok"))
        and partial.get("address") == expected["address"]
        and partial.get("balance") == above_later
        and 0 < above_later < expected["balance"],
        f"restored at height {later}: address {partial.get('address')}, balance "
        f"{partial.get('balance')} piconero; the coinbase at or above that height is {above_later} of "
        f"{expected['balance']}",
    )

    detail.update(
        {
            "blocks_mined_for_this_cell": len(paid),
            "coinbase_piconero": expected["balance"],
            "coinbase_transactions": len(expected["txids"]),
            "expected_address": expected_address,
            "engine_address": source_address,
            "restored": {key: restored.get(key) for key in ("address", "balance", "txids", "error")},
        }
    )

    if controls is not None:
        detail.update(_polyseed_controls(
            chain,
            controls,
            expected=expected,
            restored=restored,
            facts=facts,
            phrase=phrase,
        ))
        detail["controls_run"] = [row["control"] for row in controls.rows]
    return detail


def _polyseed_controls(
    chain,
    controls: Controls,
    *,
    expected: dict,
    restored: dict,
    facts,
    phrase: str,
) -> dict:
    """The cases this cell has to see rejected, recorded as they happened.

    Everything here runs through the same comparison and the same RPC the cell
    itself uses, so a control cannot pass by exercising a different code path
    from the one a reader is being asked to trust.
    """

    # One field at a time: an address that is another wallet, a balance one
    # piconero too high, and a transaction the restore does not have.
    decoy_address = expected["address"][:-1] + ("2" if expected["address"][-1] != "2" else "3")
    for name, perturbation, keyword in (
        ("the_address_comparison_fails_on_an_address_alone", {"address": decoy_address}, "address"),
        (
            "the_balance_comparison_fails_on_a_balance_alone",
            {"balance": expected["balance"] + 1},
            "balance",
        ),
        (
            "the_history_comparison_fails_on_a_transaction_alone",
            {"txids": list(expected["txids"]) + ["0" * 64]},
            "history",
        ),
    ):
        ok, message = compare(dict(expected, **perturbation), restored)
        controls.must_fail(name, not ok and keyword in message, message)

    # A wallet on the same chain that is not the one the words derive sees none
    # of this cell's coinbase.
    _close(chain)
    decoy = _create(chain, "polyseed-decoy")
    decoy_balance = _balance(chain)["total"]
    controls.must_fail(
        "a_decoy_wallet_on_the_same_chain_reports_no_coinbase",
        decoy != expected["address"] and decoy_balance == 0,
        f"a wallet created on this chain at {decoy} reports {decoy_balance} piconero; the chain paid "
        f"{expected['balance']} to {expected['address']}",
    )

    # A restore that has not been refreshed reports zero, and the money is there
    # after a refresh: the two states are different and the report has to show
    # which one it is looking at.
    _close(chain)
    _rpc(
        chain.wallet_port,
        "restore_deterministic_wallet",
        {
            "filename": "polyseed-unrefreshed",
            "password": "",
            "seed": phrase,
            "restore_height": 1,
            "language": "English",
        },
        timeout=300,
    )
    before_refresh = _balance(chain)["total"]
    _rpc(chain.wallet_port, "refresh", {"start_height": 0}, timeout=300)
    after_refresh = _balance(chain)["total"]
    controls.must_fail(
        "an_unrefreshed_restore_reports_zero_and_the_real_balance_after_refresh",
        before_refresh == 0 and after_refresh == expected["balance"],
        f"before refresh {before_refresh} piconero, after refresh {after_refresh} piconero, the chain "
        f"paid {expected['balance']}",
    )

    # A restore started above the heights this cell mined derives the right
    # wallet and finds nothing: a wrong height is a visible zero, not a silent
    # lost wallet.
    _close(chain)
    above = _restore(chain, "polyseed-above-tip", phrase, height=int(facts.tip) + 5)
    controls.must_fail(
        "a_restore_started_above_the_mined_heights_reports_zero",
        bool(above.get("ok")) and above.get("address") == expected["address"] and above.get("balance") == 0,
        f"restored at height {int(facts.tip) + 5}, above the tip {facts.tip}: address "
        f"{above.get('address')}, balance {above.get('balance')} piconero",
    )

    # One word changed: the phrase is no longer the phrase, and the pipeline must
    # not land in the funded wallet.
    _close(chain)
    words = phrase.split()
    replacement = next(word for word in seedformats.WORDS if word != words[-1])
    changed = " ".join(words[:-1] + [replacement])
    altered = _restore(chain, "polyseed-changed-word", changed, height=1)
    controls.must_fail(
        "a_changed_word_does_not_restore_the_funded_wallet",
        (not altered.get("ok")) or altered.get("address") != expected["address"],
        f"the phrase with its last word changed returned "
        f"{altered.get('error') or altered.get('address')}, against the funded {expected['address']}",
    )

    # A passphrase nobody used: a valid wallet, a different one, and a wallet
    # cannot tell. This is the case the cell exists to make loud.
    _close(chain)
    offset = _restore(chain, "polyseed-wrong-passphrase", phrase, offset=POLYSEED_CELL_PASSPHRASE, height=1)
    # Monero's own functional test pins the same phrase with the passphrase
    # "abc" to 49Pem..., so this control is anchored upstream as well: the wallet
    # a passphrase produces is a different wallet, and it is the one upstream CI
    # says it should be.
    controls.must_fail(
        "a_wrong_passphrase_restores_a_valid_wallet_that_is_not_the_funded_one",
        bool(offset.get("ok"))
        and offset.get("address") != expected["address"]
        and offset.get("balance") == 0,
        f"restored with the passphrase {POLYSEED_CELL_PASSPHRASE!r}: address {offset.get('address')}, "
        f"balance {offset.get('balance')} piconero; the funded wallet is {expected['address']} and the "
        f"passphrase wallet upstream publishes is {POLYSEED_CELL_PASSPHRASE_ADDRESS_MAINNET}",
    )

    # Monero's own functional test says which wallet that passphrase produces, so
    # the comparison is recorded even though it is not what the control asserts:
    # an engine whose seed offset is right lands on it, and a reader can see
    # whether this build did.
    controls_notes = {
        "passphrase_wallet": {
            "published_by": "monero tests/functional_tests/wallet.py:558-567",
            "address": POLYSEED_CELL_PASSPHRASE_ADDRESS_MAINNET,
            "observed": offset.get("address", ""),
            "matches_upstream": offset.get("address") == POLYSEED_CELL_PASSPHRASE_ADDRESS_MAINNET,
        }
    }
    return controls_notes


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
        polyseed_detail = cell_polyseed(
            chain,
            polyseed_checks,
            blocks=polyseed_blocks,
            phrase=POLYSEED_VECTOR,
            decoder=dict(POLYSEED_VECTOR_REFERENCE),
        )
        polyseed_report = _cell_report(CELLS[3], polyseed_checks, polyseed_detail)
        report["cells"].append(polyseed_report)
        report["unproven"] = unproven_parts(
            polyseed_restore_proven=polyseed_report["status"] == "proven"
        )

    report["elapsed_seconds"] = round(time.time() - started, 1)
    passed = sum(len([row for row in cell["checks"] if row["ok"]]) for cell in report["cells"])
    total = sum(len(cell["checks"]) for cell in report["cells"])
    refused = [cell["id"] for cell in report["cells"] if cell["status"] == "refusal recorded"]
    report["summary"] = {
        "checks_passed": passed,
        "checks_run": total,
        "cells_proven": sum(1 for cell in report["cells"] if cell["status"] == "proven"),
        "cells_total": len(report["cells"]),
        "cells_refusal_recorded": len(refused),
        "unproven_parts": len(report["unproven"]),
    }
    # A run where every check passed and a cell could only record a refusal is
    # not a pass. Two of those passing checks are true only because the engine
    # cannot do the thing they describe, so "14 of 14" would read as coverage the
    # run does not have. The status says which of the three it is, and why.
    if passed != total or not total:
        report["status"] = "fail"
    elif refused:
        report["status"] = "incomplete"
        report["status_reason"] = (
            "every check passed, and "
            + ", ".join(refused)
            + " recorded a refusal rather than a restore: a refusal is a proven behaviour of that "
            "engine and not a proven cell"
        )
    else:
        report["status"] = "pass"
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
    if report.get("status_reason"):
        print(report["status_reason"], file=sys.stderr)
    return 0 if report["status"] in {"pass", "incomplete"} else 1


if __name__ == "__main__":
    import sys

    raise SystemExit(main())
