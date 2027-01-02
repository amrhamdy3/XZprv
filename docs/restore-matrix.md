# The restore matrix, 18 Dec 2026

This document is the matrix itself: four kinds of seed down one side, and for
each one what the person holds, what this build does with it, what the chain
says the answer is, and what the check compares. It says which cells were
exercised on a throwaway local chain, which one was proven by a CI run against a
build of monero master, and which parts are still unproven. It also names the
one behaviour that matters more than coverage: a wrong passphrase or a wrong
offset must fail loudly, not return an empty wallet.

Run it with the official Monero binaries:

```
XZPRV_MONERO_BIN=/path/to/monero python3 -m xzprv restore-matrix --json-out evidence/restore-matrix.json
```

The report carries one elapsed time for the whole run and no per-cell timing, so
it cannot show where the 54.1 seconds went; the cells' own block counts are in it.

The run in `evidence/restore-matrix.json` was made with `--blocks 61` (the code's
default is 75) and took 54.1 seconds; it mined 61 blocks on a
peerless local stagenet node, made throwaway wallets, paid two of them and
restored six times. 14 checks over 12 distinct names - the wallet-password cell
re-uses two of the legacy cell's rows, so it adds a second password, not a second
piece of evidence - all passing, three cells proven by that run, and
the polyseed cell recording the pinned engine's refusal: a refusal is a proven
behaviour, not a proven restore, and the run reports the two separately.

The polyseed cell runs in one of two shapes, and says which in the report. Given
an engine that reads a 16-word phrase, it restores the same 16 words into a fresh
wallet, pays the chain at the address an expectation outside the engine names,
and compares that wallet with the chain on address, balance and coinbase history,
exactly as the legacy row does. Given an engine that cannot read the format, it
records the refusal and the absence of a wallet file - and only after a 25-word
seed restores in the same process, so a dead RPC or a missing wallet file cannot
be recorded as the engine refusing the format. That shape is labelled
`refusal recorded`, never `proven`.

Where the expected address comes from is the whole question, and the cell does
not answer it with the engine. It restores monero's own pinned phrase: monero's
functional test asserts that a 16-word phrase restores to an address
(`tests/functional_tests/wallet.py:108-110` at the commit the CI job builds), and
the passphrase variant at `:558-567` pins the same words with `seed_passphrase
"abc"` to a second address. Both addresses are upstream, not this build's and not
this repository's, and a wrong derivation cannot produce either. The
wrong-passphrase control restores with `"abc"` and has to land on the second one.
`POLYSEED_CELL_REFERENCE` in `xzprv/live/xmr_matrix.py` carries both and what
they rest on, including the limit: the unit test in
`tests/unit_tests/mnemonics.cpp:334-342` only proves a 16-word phrase parses, not
that a key is derived from it, so the derivation rests on the functional test.

The pinned release cannot fill this cell, so a build of monero master fills it:
`scripts/polyseed_matrix_cell.py` starts a private regtest chain and runs the
matrix's own cell on it, and `.github/workflows/polyseed-master.yml` builds a
pinned monero commit and does that from it. The workflow proves first, from the
tree it built and from the built `monero-wallet-rpc`, that a 16-word phrase
reaches the polyseed decoder (`scripts/polyseed_source_proof.py`), and it gates
on the report's content rather than on a script's exit code. The report it writes
is `evidence/polyseed-cell-master-<xzprv sha7>-<monero sha7>.json`, in the shape
`xzprv/live/polyseed_evidence.py` builds: the monero commit and binary hashes,
the checks counted by side, the controls that had to fail, and the parts this run
leaves unproven.

The 22 Dec run (`51113816599`, monero master `83d90c7`) is history, not the
current shape: it ran the cell script as it stood then and printed that script's
own nine checks, and its expected address was the engine's. `tests/test_matrix_polyseed.py`
drives the current cell against a scripted engine and chain, and
`tests/test_polyseed_evidence.py` holds the evidence rules. One part of the
passphrase cell is still unproven on the chain: the polyseed encryption
passphrase, which is proven offline only.

## The matrix

| kind | what the user holds | what the tool does | what the chain says the answer is | what the check compares |
| --- | --- | --- | --- | --- |
| **legacy 25-word** | the 25 words, a restore height, a wallet password | restores through the engine at the height the user names | the coinbase outputs and the payment transaction, read from the daemon | the restored address, balance and transaction ids against the chain |
| **seed offset** | the 25 words, a restore height, a seed offset passphrase, a wallet password | restores with the offset, which the engine applies to the derived key | a wallet on this chain that was paid through that offset | the same three, for the right offset, a missing one and a wrong one |
| **passphrase** | the 25 words and a wallet password; separately, a polyseed with an encryption passphrase | restores, then reopens the file with the right password and a wrong one; reads an encrypted polyseed with and without its passphrase | the same chain payment as the legacy row | the address, which a wallet password must not change, and the engine's refusal of a wrong one |
| **polyseed 16-word** | the 16 words, which carry the wallet birthday themselves | restores the same 16 words into a fresh wallet, on an engine that reads polyseed, and records the engine's refusal when it does not | the address the words derive, and the coinbase outputs this chain paid it | the restored wallet's address, balance and coinbase history against the chain; or, for an engine that cannot read the format, the refusal and the absence of a wallet file |

Two rows are worth reading twice.

**The seed offset row is the one that goes wrong quietly.** The same 25 words
with no offset and with the offset used at creation derive two different
wallets, and both are valid. Restoring without the offset does not fail: it
opens a wallet with the right-looking phrase, zero balance, and no history. A
tool that prints "restored, 0 XMR" has told the user their funds are gone. This
run therefore compares addresses first and says, in the failure itself, which
two wallets are being confused:

> the restored wallet derives address 56hMQP4D…; the chain paid 561RqXN1…. Those
> are two different wallets: this one has 0 piconero and will never receive the
> payment, so the seed, the offset or the passphrase used here is not the one
> that wallet was made with

**The passphrase row has two different meanings behind one word.** In Monero
master's `src/mnemonics/polyseed/polyseed.cpp`, a passphrase on a polyseed is a
decryption key when the phrase carries the encrypted feature bit, and a seed
offset on the derived key when it does not. The comment above
`data::generate_secret_key` states the strategy and says why: one third-party
wallet app encrypts the seed with the passphrase instead of offsetting it, and
core restores those too. For a legacy 25-word seed a passphrase is always the
offset. The same field in the restore JSON (`seed_passphrase`) carries both,
which is why a tool that guesses wrong is a tool that restores a different
wallet.

## What was proven, and how

| cell | status | the checks that carry it |
| --- | --- | --- |
| legacy 25-word | proven | `legacy_seed_restores_the_address_the_chain_paid`, `legacy_restore_balance_equals_the_chain_payment`, `legacy_restore_names_the_chain_transaction`, `the_comparison_can_fail` |
| seed offset | **engine self-consistent**, not proven | `a_seed_offset_changes_the_wallet_it_derives`, `offset_restore_matches_the_chain`, `a_missing_offset_is_reported_as_a_different_wallet`, `a_wrong_offset_is_reported_as_a_different_wallet`. Every one of them compares the engine with an address the same engine derived: nothing independent derives the offset wallet yet, so the row shows the engine agrees with itself about the offset |
| passphrase (wallet password) | proven | `a_wallet_password_does_not_change_the_restored_wallet`, `a_wrong_wallet_password_is_refused_by_the_engine` |
| passphrase (polyseed encryption) | **unproven on the chain**; proven offline | `tests/test_seedformats.py`: the right passphrase recovers the published secret, a wrong one produces a phrase that still validates with a different secret |
| polyseed 16-word | a restore when the engine reads the format, a recorded refusal when it does not | with an engine that reads polyseed: `polyseed_decoder_derives_the_address_the_engine_restores`, `polyseed_restore_returns_the_address_the_chain_paid`, `polyseed_restore_balance_equals_the_chain_coinbase`, `polyseed_restore_names_the_coinbase_transactions`, `the_polyseed_comparison_can_fail`, `polyseed_restore_needs_no_height_from_the_user`, `polyseed_cell_mined_the_blocks_it_expects`, `polyseed_restore_at_a_later_height_excludes_the_earlier_blocks`; with the current release: `the_pinned_engine_refuses_a_polyseed_and_says_why`, `a_refused_polyseed_leaves_no_wallet_behind`, `a_legacy_restore_succeeds_in_the_same_process`. The full set is `CELL_CHECK_SETS` in `xzprv/live/xmr_matrix.py`, and a cell whose recorded names are not exactly that set is a failed report |

Every check has a sentence saying what it proves, in `MATRIX_CHECKS` in
`xzprv/live/xmr_matrix.py`. `tests/test_restore_matrix.py` fails if a check runs
without a description or a description outlives its check, the same rule the
acceptance catalogue already holds.

Two facts the run established that are easy to get wrong:

- **A wallet password is file encryption, not seed material.** The same seed
  restored under a second password derives the same address. A wrong password
  is refused by the engine when the file is opened (`Invalid password.`), so it
  cannot produce a wrong wallet, only a refusal.
- **A seed offset is seed material.** The same seed with an offset derives a
  different address, and the offset never appears in the phrase.

### The offset is a mask, not a cipher

Monero does not encrypt the phrase with the offset, whatever the name invites a
reader to assume. `cryptonote::decrypt_key`
(`src/cryptonote_basic/cryptonote_format_utils.cpp`, read in the v0.18.5.5
source this project pins) hashes the passphrase with CryptoNight and subtracts
the hash from the spend key as a scalar, modulo the curve order:

```c
crypto::hash hash;
crypto::cn_slow_hash(passphrase.data(), passphrase.size(), hash);
sc_sub((unsigned char*)key.data, (const unsigned char*)key.data, (const unsigned char*)hash.data);
```

The phrase is never touched. The offset is a shift of the key, not a
transformation of the words, and three things follow that the rest of these
documents must not contradict:

- **Nothing to authenticate.** No tag, no checksum, no way for a tool to tell a
  wrong offset from a right one. Two different offsets give two valid wallets,
  which is exactly why the checks here compare addresses instead of looking at
  the phrase.
- **Not confidentiality.** Whoever holds the phrase still needs the offset to
  reach the wallet, and whoever holds both has the wallet. That is why this
  project calls an offset seed material: it decides which wallet the words
  derive. It is not a cipher, and no document here may offer it as one.
- **The report that renamed it.** `monero-project/monero#4104`, "Monero seed
  encryption is vulnerable to known-plaintext key recovery", opened 6 Jul 2018,
  is why the feature is called a seed offset: Monero closed it on 12 Jul 2018 by
  renaming the feature, and kept the construction.

A polyseed passphrase is a different mechanism with the same lesson. It is a
keystream mask over the secret rather than a cipher with a tag: the project
derives it with PBKDF2-SHA256 and XORs the secret
(`xzprv.seedformats.passphrase_mask`, checked byte for byte against an
independent implementation in `tests/test_seedformats.py`), so a wrong
passphrase produces a phrase that still validates and a secret that is simply
different.

### What the workflow proves, and what it does not

`polyseed-master.yml` runs on `workflow_dispatch` or a push to
`polyseed-master`. It builds monero master from a shallow clone, asks the built
wallet RPC to read a published 16-word polyseed
(`scripts/polyseed_engine_probe.py`), then runs the matrix's own cell on a
private regtest chain (`scripts/polyseed_matrix_cell.py`) and prints the cell's
report on the run's summary page. The cell is the matrix's, not a second copy of
it: one restore, one comparison, one set of checks, whether it runs here or in
`restore-matrix`.

That script against the pinned release is `evidence/polyseed-cell-v0.18.5.5.json`:
`"status": "skipped"`, the engine's refusal in the cell's own check, and no
wallet file left behind. It is what the script does when there is nothing to
restore, and it is a real run against the binaries, not a stub.

The green run is
<https://github.com/amrhamdy3/XZprv/actions/runs/51113816599>: main at `7150abc`,
monero master `83d90c7`, 13m 40s, both steps passing. Its summary carries nine
checks, all true, `"status": "pass"`, a `fakechain` at height 1 with 100 blocks
mined, and the same address, the same balance and the same 100 incoming rows on
the original wallet and on the restored one. Those nine were the cell script's
own names, before it was made to run the matrix's cell; the next green run
carries the six checks named above instead, and a run in that shape has not
happened yet.

That proves one thing: a build of monero master creates a wallet whose seed is
16 words, is mined to on a private regtest chain, and is restored from the same
16 words into a fresh wallet that reports the address, the balance and all 100
incoming outputs the chain paid. The same run made with the cell as it stands now
would say it in the matrix's checks instead of its own, and would mine to the
address the published vector derives rather than to a wallet the engine created.

It proves nothing wider. Not mainnet, not stagenet, not any release, not a
wallet app a person holds. It does not touch the wrong-passphrase case: the cell
restores with the right phrase only, so that case stays unproven on a chain,
where the section below leaves it. A green run means the nine checks in that
report, and nothing beyond them.

## Why no release fills the polyseed cell

This cell has been filled once, and what filled it was not a release. Run
51113816599, on a build of monero master `83d90c7`, created a wallet whose seed
was 16 words, mined 100 blocks to it, restored the same 16 words into a fresh
wallet and matched address, balance and all 100 incoming outputs against values
read from the chain. That is the claim the row above rests on today, with the
caveat the row states: the cell script now runs the matrix's cell, so the shape
of the next proof is the matrix's checks, not the nine that run printed.
<https://github.com/amrhamdy3/XZprv/actions/runs/51113816599>

The section below stays because it is why the pinned release cannot do the
same, and why the refusal is still a proven behaviour of that release.

The format is in Monero master and in no release. Read from the record rather
than recalled:

- **The current release refuses a 16-word phrase, master reads it, and the next
  release branch will.** v0.18.5.5 contains no polyseed code at all: it refuses a
  16-word phrase in `src/mnemonics/electrum-words.cpp` because that tag accepts
  only 12, 24 or 25 words. Master reads it since `c8699f24`, merged as
  `43c31c2a` ("Merge pull request #10765") on 20 Sep 2026, which added
  `src/mnemonics/polyseed`, the `external/polyseed` submodule at `91b0a954`, and
  the wallet2, Wallet API, CLI and RPC wiring. The unreleased `release-v0.19`
  branch (cut 31 Jul 2026) has it backported on 7 Nov 2026 (`d5defd99b`) with
  four follow-up fixes. "No released engine reads polyseed" is true today and is
  not a statement about the next release.
- `monero-project/monero` PR #10765 merged polyseed support into master on
  20 September 2026; PR #11385, merged 2 October 2026, is the follow-up that
  wipes the stack buffers in `src/mnemonics/polyseed/pbkdf2.c`.
  <https://github.com/monero-project/monero/pull/11385>
- PR #11855, opened 10 December 2026 and still a draft, proposes refusing to
  create new legacy seeds and warning on restore; it was moved back to draft
  because a polyseed feature bit may be used to separate Ed25519 polyseed
  wallets from a future curve. <https://github.com/monero-project/monero/pull/11855>
- The newest release is v0.18.5.5 (7 December 2026), and its wallet RPC rejects
  a 16-word phrase with `Electrum-style word list failed verification`. That
  refusal is recorded as a proven behaviour of the release: the engine fails
  loudly instead of restoring something else. The restore itself is proven by no
  release, because no release reads the format; it is proven only by the master
  run named above.

What the offline half proves instead, from the polyseed source and the
published vectors in `tests/data/restore-matrix-vectors.json`:

- the phrase decodes to the reference secret: the vector `tevador-en1` from
  `tevador/polyseed` `tests/tests.c` decodes to its published 19-byte secret and
  birthday index 1 (December 2021), and four-letter prefixes decode to the same
  secret, as the format says they must;
- a word with a wrong prefix, a word longer than the one it starts, and a
  single changed word are each refused, the last one by the checksum;
- **a wrong passphrase is not detectable at the format layer.** `polyseed_crypt`
  XORs the mask into the secret, clears the encrypted bit and *recomputes the
  checksum*, so decrypting with the wrong passphrase yields a phrase that
  validates and a secret that is simply different. That is why the matrix
  compares against the chain and never against the phrase.

A wrong passphrase is the shape of the problem this matrix exists for: it is
invisible at the format layer, so only a comparison against the chain can catch
it. The wrong-passphrase case has not been run against a chain; what is proven on
a chain is the correct restore, in the polyseed cell above.

## The passphrase normalisation defect

`cake_wallet#3722` is the open bug where a passphrase is not NFKD-normalised, so
some encrypted seeds restore to a different wallet. The defect is reproduced on
purpose in `tests/doubles/raw_bytes_derivation.py`, which lives in the test tree
only and is not packaged. The test shows three things:

- for an ASCII passphrase the double and the correct implementation agree, which
  is why the bug survives ordinary testing;
- for `café wallet` the composed and decomposed forms are different bytes and
  give different masks unless the passphrase is normalised first;
- `xzprv.seedformats.passphrase_mask` normalises with NFKD exactly as polyseed
  and Monero's binding do, and its output for `password` matches OpenSSL's
  PBKDF2 byte for byte.


## Two-wallet comparison: the same seed in two implementations

A matrix that compares one engine against the chain cannot catch a defect the
engine and its own command-line tool share. The offset pair run on 18 December
showed `monero-wallet-cli` and `monero-wallet-rpc` agreeing on both derivations,
which is agreement inside one codebase, not independence.

So the same seed was derived a second time by a different implementation:
**monero-python 1.1.1** for the mnemonic, the keys, the base58 address and the
keccak checksum, with **pycryptonight** for the one hash the offset needs. The
offset is applied the way Monero's own `decrypt_key` does it, as
`sc_sub(spend_key, cn_slow_hash(passphrase))`, and the result is handed to
monero-python as a spend key so that everything after that point is its code.
Because Monero derives the view key from the spend key, the offset moves both:
the address changes, and so does every view key the wallet could share. A
sentence that says only the spend key moves is describing half of it.

The two columns below are a second decoder of ours against the engine, not an
independent audit: the harness is ours, it runs our offset derivation, and the
word "independent" does not attach to it anywhere in this repository.

| derivation | our second decoder (monero-python 1.1.1) | monero-wallet-rpc v0.18.5.5 | agree |
| --- | --- | --- | --- |
| the 25 words, no offset | `499Gc8k4…uGn` | `499Gc8k4…uGn` | yes |
| the same words, offset `two-wallet-offset` | `44knwEpC…Nj` | `44knwEpC…Nj` | yes |

`evidence/two-wallet-legacy.json` is a historical capture of that run, kept as a
record of what was run on 21 Dec and not as evidence a reader can reproduce: the
25-word seed is recorded only as a fingerprint, so the two addresses cannot be
re-derived, and `scripts/two_wallet_check.py` imports `pycryptonight` at module
level, which is in no requirements file. Both are stated in `evidence/README.md`.

What it showed: a second decoder of ours derived the same wallet as the engine
from the same legacy seed, with and without an offset, so the legacy row of the
matrix is not a property of one codebase. Because the harness cannot be run from
a clean checkout, no claim in this repository rests on it. What it does not prove: anything about a
polyseed (no implementation here reads one), and nothing about a wallet app a
user actually holds, which is the next independent side worth adding.

The offset hash is the one piece this run trusts from a library rather than from
Monero: `pycryptonight` was checked against Monero's own `tests/hash/tests-slow`
vectors before it was used, and the whole run is a one-off, not a CI job.

## Test vectors

`tests/data/restore-matrix-vectors.json` holds the offline vectors, each with
its provenance: `published` (copied from an upstream source, independent of this
build), `derived` (produced here and cross-checked against an independent
implementation) and `generated` (from a run on a throwaway chain, published as a
fingerprint only). The chain vectors are not in that file, because their
expected values are chain facts: they are in `evidence/restore-matrix.json`,
where the seed and the offset appear only as SHA-256 fingerprints.

## Recorded numbers that do not reconcile

Some numbers in these records have disagreed with the code or with each other.
They stay here, written down rather than rounded off, and each says whether it is
settled or still open.

- **The captured chain record.** Still open. The 29 December capture in
  `evidence/restore-matrix.json` records `blocks_mined: 61` and `tip: 68`, and
  then a payment at height 70 and a second at height 81. `tip` is the daemon's
  height minus one straight after the mine, and `blocks_mined` is the number the
  run asked for, so the two differ by seven blocks here; the capture before it
  differed by thirteen, which is what rules out a fixed offset and a chain that
  already held blocks: `LocalMoneroChain.mine` waits until the polled height
  reaches `start + blocks` and then stops mining, polling every 0.4 seconds, and
  the daemon mines on while that poll and the `stop_mining` round trip take
  effect. Blocks that land in that gap are counted in `tip` and not in
  `blocks_mined`. The payment heights fit the recorded tip, so the record is one
  chain and the gap is overshoot; the exact size of the overshoot belongs to the
  machine and the moment, and it will differ again on the next run.
- **The subaddress check count.** `docs/status.md` used to say the subaddress run
  has "9 wallet checks". `evidence/subaddress-recovery.json` holds 12 named
  checks, all true, plus the two negative controls, and the run reports no split
  into categories. Which three of the twelve were meant to be excluded is not
  recorded anywhere, so the count in `docs/status.md` is now the one the file
  shows: 12.
- **The matrix summary's cell count.** Settled on 26 December 2026 by re-running
  the command: `evidence/restore-matrix.json` now carries `cells_proven: 3` of
  four and labels the polyseed cell `refusal recorded`, which is what the rows
  above say. Before that run the file carried `cells_proven: 4` and called the
  polyseed cell `proven`, because it was written on 18 December, before the
  report learned to tell a proven restore from a proven refusal (commit
  `be01e71`, 22 December).

## What this does not claim

- Nothing about mainnet, and nothing about a chain mature enough to hide
  amounts. The chain here is a local, peerless stagenet node on a young hard
  fork; every wallet in the run is throwaway and deleted with it.
- Nothing about a polyseed restore on mainnet or stagenet, or by any release:
  the restore above is proven on a private regtest chain with a build of monero
  master, and nowhere else.
- Nothing about wallet behaviours other than the engine this build pins,
  monero-wallet-rpc v0.18.5.5. A different wallet restoring the same seed to a
  different wallet is exactly the cross-wallet comparison this matrix is shaped
  for and does not yet do.
