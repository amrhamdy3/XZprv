# Changelog

Entries are written from the commits, grouped by release. XZprv is a test-only
prototype: a release records what the tree does, and carries no support promise.

## Unreleased - the polyseed cell's expectation comes from upstream, 2 January 2027

Not tagged and not released.

### Changed

- The polyseed cell restores monero's own pinned phrase and compares the engine
  with an address monero's functional test asserts
  (`tests/functional_tests/wallet.py:108-110`), not with the engine's own reading
  of the same phrase. The passphrase variant at `:558-567` is the
  wrong-passphrase control, so both addresses the cell uses come from outside
  this repository and outside the engine under test.
- `cell_status` needs the exact set of checks a cell's shape records
  (`CELL_CHECK_SETS`, `REFUSAL_CHECK_SETS`): a cell that stops recording a check
  is a failed report, not a smaller proof.
- The seed-offset cell is labelled `engine self-consistent`, not `proven`:
  nothing independent derives the offset wallet yet.
- `_restore` refreshes from the restore height instead of zero, so a restore
  height can be observed at all.
- The polyseed checks gained a mined-blocks guard, a restore at a later height
  that has to exclude the earlier blocks, a legacy restore in the same process
  before a refusal counts, a 25-word assertion on the legacy row, and the amount
  the chain shows it paid.
- `docs/restore-matrix.md` says what a chain can say about the address - one-time
  outputs its keys can spend - instead of claiming a block names an address.

### Added

- `xzprv/live/polyseed_evidence.py`: the evidence file in the
  `xzprv.evidence.polyseed-cell/1` shape, with checks counted by side, controls
  that have to be observed failing, `not_proven` and `cannot_be_trusted` carried
  in the file, and an assertion that a proven file cannot have an
  engine-derived expectation.
- `scripts/polyseed_source_proof.py`: the eight source lines a 16-word phrase
  passes through, plus the same code as symbols in the built wallet RPC.
- `tests/test_polyseed_evidence.py` (10 tests): the rules that make `proven`
  mean something, held offline.

## Unreleased - the polyseed cell restores, 29 December 2026
## v0.4.4 - 2 January 2027

v0.4.4 is the release whose desktop binaries can run what its notes present. The
v0.4.3 binaries could not run `restore-matrix` at all: the one-file build carried
no `xzprv/data`, so the command died on a missing polyseed wordlist, and nothing
in the release workflow ran it. The build carries the data now, and the gate runs
the command and requires its exit 2 refusal. The rest of this release is what the
2 January audit found in the sealed container, the CLI surface and the
documentation, and the work that landed on `main` after v0.4.3 - the restore
claim and its checks, the attestation, the key agreement as a suite slot, the
protocol-generation field and the polyseed matrix cell. Those are the sections
below this one, recorded as they were written.

### Fixed

- The desktop build could not run `restore-matrix`. PyInstaller was given no
  `--add-data`, so the wordlist the command reads first was never in the bundle,
  and the v0.4.3 release notes present that command as the release's evidence.
  The build adds `xzprv/data` with the platform's own path separator, and the
  smoke test on each runner runs the command and requires exit 2 with the
  `XZPRV_MONERO_BIN` line, which is what a machine without the Monero binaries
  gets. Commit `fb09e37`.
- The release gate ran with the sealed backup's tests skipped: the extra was
  installed only for the binaries, so a tag whose backup could not be opened
  could ship from a green run. The gate installs `requirements/backup.txt` before
  it gates, and both the gate and the suite pin their skip count at 49, so a
  module that stops being collected fails the job. Commits `fb09e37`,
  `4303122`.
- `backup open` wrote its output into the target file directly. A write that
  could not finish left a prefix of the recovery at the path the user asked for,
  and with `--force` it destroyed the older recovery before writing the new one.
  The bytes go to a temporary in the same directory, are fsynced, renamed over
  the target, and the directory is fsynced after the rename. Commit `5163896`.
- The size bound `open` applied before parsing was the version 1 header length,
  so it refused a suite 2 container this build had just sealed, 4,403 bytes
  before the end of what `seal` can produce. The bound is now the largest header
  any suite carries, and the payload is checked against the payload bound once
  the header is parsed. Commit `5163896`.
- Refusals that named the wrong cause, or none:
  - a container that cannot be read is a refusal naming the path rather than an
    `OSError` traceback, and a write that cannot finish is one line and exit 1;
  - a suite 2 key file carries no public half in its secret key, so a damaged key
    file and another recipient's key cannot be told apart there; the refusal says
    both and names the suite instead of sending the reader after a key they do
    not have;
  - a version 2 header that declares key material the file does not carry says
    how many bytes short the file is;
  - a password prompt with no terminal is a refusal, not a `getpass` traceback
    (`e4a6184`);
  - a bad `--view-key` value and an unreadable `--fixtures` directory are usage
    errors with exit 2 (`8243c7f`);
  - `backup` with no subcommand says why it exits 2 (`fe707c7`).
- A failed per-subaddress balance read became a zero that the acceptance check
  then compared against. It propagates as an error now (`506e6b7`, `76e4085`).
- A signed transaction was described as dropped when the engine still holds it
  and can relay it. The wording says kept (`8c5993a`, `225517c`).
- Fourteen claims in the documentation were corrected against the code, the
  evidence and the tag: the restore matrix is in v0.4.3, the tag is dated 23
  December, container version 2 belongs to the second suite and to no release,
  the "independent audit" is an internal review, the cryptography statements are
  scoped to the wallet path, and the headless console's three lines and the
  `restore-check` line match what runs. Commit `2ac03b5`.
- `docs/status.md` said the restore matrix's expected values came from the chain
  and not from the wallet. That was false for the address in three of the four
  cells, and the row now says what the chain confirms and what it does not.
- The sdist could not run its own suite: it carried no `tests/__init__.py` and no
  fixtures. It carries both, and the tests that read docs, scripts and
  requirements skip in an unpacked archive instead of failing. Commit `c8f455c`.

### Added

- `ruff` and `mypy` as their own CI job, hash-pinned in `requirements/lint.txt`
  and kept out of the release gate's installs. Commit `d50bd69`.
- CI compares the claim files' keys, check names and meanings against the
  committed copies on every native run, and `update_test_count.py --check` runs
  on push so the count line in `docs/status.md` cannot drift. Commits `b101556`,
  `9f94c87`.
- The getmonero signed-list cross-check fails when it cannot happen instead of
  passing quietly, and the step that could only ever print "skipped" is gone; the
  `native` job runs `live-seed`, `live-stagenet` and `restore-matrix` too. Commit
  `4303122`.

### Tests

- The size bound, the atomic write and the three refusal messages are held by
  tests, so the next edit to any of them fails the suite. Commit `eb8c658`.
- The usage errors and the no-terminal refusal: commit `39d2b01`.
- 899 tests, 850 pass with the sealed backup's extra installed, 49 skip, measured
  at `ceb8950`. The same suite runs green in an unpacked sdist with 91 skips: the
  extra 42 are the tests that read files a source archive does not carry.

### Evidence

- The wrong-offset capture is re-made with its per-step output and compared on
  every live run (`ceb8950`), the restore-claim demo is re-captured against the
  code in this release (`e53c8d4`), the negative control reports the one piconero
  it injects rather than the whole spend, and `evidence/two-wallet-legacy.json` is
  marked a historical capture that nobody can reproduce, with the reason
  (`b101556`).

### Not claimed

- Three of the four desktop archives are run by the release workflow on their own
  runners. The Linux archive is also downloaded and run by hand before the
  release is announced; the macOS and Windows archives are not, and nothing here
  says they were.
- No chain run of the matrix's polyseed cell has been made since the cell changed
  on 29 December: the 22 December master run proved the restore with the cell
  script as it stood then.
- `make capture-ui` still writes the same frame twice. Both images show the
  finished run, so they are not evidence of an initial state, and
  `docs/status.md` says so instead of claiming two states. Changing it needs a
  machine with GTK 3 and Xvfb to verify the fix, so the script is untouched and
  this is the one audit item deferred rather than done.
- `ruff` runs `E9,F63,F7,F82` only; `F` alone has 25 findings. `mypy` covers the
  32 modules that are clean today, and the 18 that carry 69 findings are excluded
  in `pyproject.toml` with the reason written there.

### the polyseed cell restores, 29 December 2026

#### Changed

- The restore matrix's polyseed cell is a restore cell, not a refusal recorder.
  Given an engine that reads a 16-word phrase it restores the published vector
  into a wallet, mines to the address the phrase derives, restores the same 16
  words into a fresh wallet and compares address, balance and coinbase history
  against what the daemon says the chain holds - the treatment the other three
  cells get. Given an engine that cannot read the format, the pinned release
  v0.18.5.5, it records the refusal and the absence of a wallet file.
- A cell's status now comes from the checks that ran, not from a fixed field: a
  cell whose passing checks are all refusal checks is `refusal recorded`, and
  never `proven`. `proves_a_restore=False` is gone from the polyseed cell.
- `scripts/polyseed_matrix_cell.py` runs the matrix's own cell instead of a
  second copy of it, so the master-build workflow and `restore-matrix` report the
  same checks. The `polyseed-16` entry leaves the unproven list only when a cell
  proved a restore, and a new entry names what no cell proves: that another
  implementation derives the same wallet from the same 16 words.
- `evidence/restore-matrix.json` is the 29 December capture: 14 checks passing,
  three cells proven, the polyseed cell `refusal recorded` by v0.18.5.5, and the
  cell's detail carrying `engine_reads_polyseed: false` and the engine's refusal.
- `evidence/polyseed-cell-v0.18.5.5.json` is the cell script run against the
  pinned release: `skipped`, with the engine's refusal and no wallet file left.

#### Added

- `tests/test_matrix_polyseed.py` (14 tests): the cell against a scripted engine
  that reads the format, one that restores to a different wallet, and one that
  refuses; the coinbase expectation is the blocks the cell mined and not the
  chain's whole history; the birthday restore asks for no height.

#### Not claimed

- No chain run of the restore checks against a polyseed-capable engine has been
  made since the cell changed: the 22 Dec master run proved the restore with the
  cell script as it stood then. `polyseed-master.yml` runs the matrix's cell now,
  and its next green run is the one that fills the row in the matrix's checks.
- Nothing about a polyseed on mainnet or stagenet, and nothing about the
  passphrase restore, which stays proven offline only.

### the attestation against a node, 26 December 2026

#### Added

- `scripts/restore_claim_live.py` signs an attestation of the live claim and
  verifies it against the node that mined the chain, so the attestation is no
  longer only checked against a recorded chain. Two controls: an attestation whose
  anchor names another block fails at `anchor_hash_matches`, and one checked
  against a key the verifier was not told to expect fails at
  `public_key_is_the_expected_one`.
- `evidence/restore-claim-live.json` now carries that run: twelve of twelve checks
  against the node, five of five restore controls, the attestation passing all
  nine of its checks, and two of two attestation controls as expected.

#### Not claimed

- No mainnet and no public network: the chain is a throwaway local testnet chain.
- Nothing about who a key belongs to: the pin is the verifier's own expectation.

### which protocol generation a receipt belongs to, 26 December 2026

#### Added

- Claim schema `xzprv-restore-claim-v2`: each receipt names its protocol
  generation, one of `ringct`, `fcmp++` or `jamtis`. A generation this build does
  not know is refused at parse.
- A restore report may state the generation it is reporting (`protocol`), and the
  receipt check compares inside that generation. A claim and a restore that name
  different generations are refused, with both named, instead of being compared.
- `scripts/protocol_generation_demo.py` and `evidence/protocol-generation.json`:
  four cases - same generation, across generations, a restore that states none,
  and a version 1 claim unchanged.
- `tests/test_protocol_generation.py` (10 tests): the schema, the refusals, and
  the four check outcomes.

#### Changed

- `outputs_recovered` says what it now refuses: a claim and a restore naming
  different protocol generations are not compared. The count stays twelve, and
  `claim_well_formed` says it reads a version 1 or version 2 claim.

#### Not claimed

- No support for FCMP++, Carrot or Jamtis: naming a generation is not
  implementing one.
- No migration, turnstile or conversion between generations.
- A version 1 claim is unchanged in bytes and in meaning; nothing retroactively
  acquires a generation it did not state.

### the key agreement as a suite slot, 26 December 2026

#### Added

- `xzprv/backup/kems.py`: the key agreement behind a suite identifier. Suite 1 is
  X25519 + ML-KEM-768 and derives byte-for-byte the secret the old
  `hybrid.py` path derived, so every container sealed before this change still
  opens. Suite 2 is X25519 + HQC-128, code-based rather than lattice-based,
  carried to prove the slot is a slot. Neither is a recommendation.
- Container format version 2: one suite byte and key-material lengths read from
  the file. Suite 1 keeps writing version 1 so containers sealed today still open
  in the implementations that already read them.
- Key file version 2, which names the suite, and a public key text form for it
  that names the suite on its own header line. A version 1 key file is suite 1.
- `xzprv backup suites`, and `backup keygen --suite NAME`.
- `scripts/suite_slot_demo.py` and `evidence/suite-slot.json`: two containers over
  one claim - 2,967 bytes at version 1, 7,370 bytes at version 2 - with the
  claim's bytes and digest identical inside both, the twelve restore checks the
  same for both, and both cross-suite attempts refused by name.
- `tests/test_backup_kems.py` (25 tests): suite compatibility, the second suite
  end to end, cross-suite refusals, one conformance vector per suite, and the
  claim and the check byte-identical across the two.

#### Changed

- `describe` names the key agreement the header carries instead of the one string
  the format had when there was only one suite.
- A secret key whose stored post-quantum public half is not the one inside it is
  refused as a damaged key file, which the old type used to do in its constructor.

#### Fixed

- Neither secret key type prints its secret halves in a `repr` now:
  `kems.SecretKey`, and the older `hybrid.KemSecretKey` that the restore scripts
  and the container layer still hold. A traceback or a log line would have
  carried the two secrets a backup is sealed to.
- `backup pubkey` reads the suite out of the key file. It used the suite 1
  helper, so a suite 2 key file, which `keygen --suite` itself writes, came back
  as a `ValueError` traceback instead of a public key.
- The suite's `public_key_of` validates the secret key first, so a key whose
  halves do not belong together is this package's refusal rather than a bare
  `ValueError` out of the X25519 library.
- A malformed container whose X25519 half is not a point is a refusal in the key
  agreement's own error type rather than a `ValueError` from the library.
- `decapsulate` validates the secret key first, so a key file whose stored public
  half is not the one inside it is refused as damaged instead of deriving a
  secret that never matches.
- A version 1 container cut short of its tag, and a version 2 container cut short
  of its tag, are refused rather than parsed into a negative payload size.
- A key file that stops after its magic is a refusal, not an `IndexError`, and a
  public key whose suite number is not ASCII digits is refused before `int()`.
- `keygen` recognises an existing suite 2 key file by its magic rather than by its
  length, so it can no longer replace one without `--force`.
- `scripts/suite_slot_demo.py` compares claim digests rather than claim lengths,
  and its verdict requires a passing twelve-check restore report for both suites
  rather than two matching reports.
- A file that already exists is tightened to owner-only before the secret is
  written, rather than by a `chmod` after the write: a write that stopped
  part-way left the key file, or the recovered wallet, at whatever mode the file
  had, which is 0o644 on a normal machine. The mode is set on the open
  descriptor, and by path where the platform has no `fchmod` - Windows raises
  `AttributeError` there, which the old handler did not catch - so the same holds
  on both.
- An attestation whose address entries are not address entries - no index, no
  address, no total - is refused as malformed, as a receipt already was, instead
  of passing the shape check and reporting a pass.
- `scripts/restore_attestation_demo.py` reads the claim back out of the container
  file it writes, so the file the demo seals is the file the attestation is about.

#### Not claimed

- No scheme is chosen, reviewed or recommended. A suite is a number in a header
  and a name in a document.
- No third-party implementation reads version 2: only this build is tested
  against it.
- Nothing here makes a wallet post-quantum.

### the restore attestation, 25 December 2026

#### Added

- `xzprv/attestation.py`: a detached, signed statement of a restore claim. It
  carries the claim's digest, the claim's summary, an anchor and a signature, so
  someone holding the public key and a chain can check what the wallet held
  without the container or the secret key. Nine named checks, each with a
  sentence saying what it proves, and a check that was not asked for is a note
  rather than a pass.
- `xzprv backup attest-keygen`, `xzprv backup attest` and
  `xzprv backup verify-attestation`. The verifier takes an expected public key, an
  optional container, and a chain from a record or a node, and exits non-zero on
  any failed check.
- `docs/restore-attestation.md`: the document, the nine checks, the keys, and what
  the whole thing proves and does not.
- `scripts/restore_attestation_demo.py` and
  `evidence/restore-attestation-demo.json`: ten cases over a synthetic claim and
  a recorded chain - three passes, including a third party holding only the
  attestation and the same claim read back out of the sealed container, and
  seven failures each at its own check.

#### Changed

- A chain whose network is not the attestation's is refused at
  `anchor_block_is_on_chain` rather than used to anchor the claim. Nothing is
  compared across networks.
- A signing key file is never replaced: `attest-keygen` refuses a path that already
  exists, because a signing key that is overwritten takes every attestation it
  signed out of reach, and the file's mode is set on the open descriptor before a
  byte is written so it is never readable by others, even briefly.
- A verifier on a machine without the `cryptography` library gets a failed
  `signature_verifies` check carrying that reason instead of an exception, and an
  attestation or chain file that is not JSON is a refusal rather than a traceback.
  A receipt that is not a receipt is refused at `attestation_well_formed` instead
  of reaching the anchoring loop.
- The signing scheme is a slot with one occupant: signing and verifying go through
  `xzprv.crypto.authorise`, `ed25519` is what this build implements, and a
  document naming a research scheme is refused with `xzprv.crypto`'s own message
  instead of a new opinion here.

#### Tests

- `tests/test_attestation.py` (43 tests when this landed; 44 at `bf182a6`): the
  document's refusals, the nine checks, a tampered signature, another key, a changed anchor, a changed amount,
  a claim that is not the attested one, a chain on another network, a research
  scheme, and the three commands end to end over a sealed container.

#### Not claimed

- No post-quantum signature: the attestation is Ed25519, and this build
  implements no post-quantum scheme.
- No proof of who the key belongs to. A signature proves a key signed.
- No sealing time, no completeness of the wallet's history, no audit and no
  production readiness.

### the restore check against a node, 25 December 2026

#### Added

- `xzprv/chainfacts.py`: `DaemonChain`, the live half of the restore claim. It
  asks a `monerod` two questions - the hash of the block at a height, and the
  transactions in it - and turns everything else into a refusal. Loopback by
  default; the node's own `nettype` is the network the checks compare against; a
  height past the tip is `None` and every other error is `ChainUnavailable`.
- `backup restore-check --chain-daemon HOST:PORT`, with `--allow-remote-daemon`
  as the opt-in for a node on another machine. `--chain FILE` still reads a
  record; the two are mutually exclusive and one is required.
- `scripts/restore_claim_live.py`: the run end to end on a throwaway
  `monerod --testnet --offline` and its wallet RPC, from the pinned Monero
  v0.18.5.5 binaries. It mines, seals a claim over what the wallet held with the
  anchor read from the node, restores the wallet from its seed, runs the twelve
  checks, and then runs five controls that must each fail at the check named for
  them. `evidence/restore-claim-live.json` is one run: 75 coinbase receipts,
  anchor height 75, twelve of twelve checks passing, five of five controls as
  expected, 17.3 seconds.
- The `native XMR proofs` CI job runs the same script on the runner and keeps the
  evidence as an artifact.

#### Changed

- `ChainUnavailable` is now an `XzprvError`, so the command line answers a chain
  refusal the way it answers every other refusal - a line saying what was refused
  and a non-zero exit - instead of a traceback.
- A block's transactions now include its coinbase. monerod answers the coinbase
  in `miner_tx_hash` and the rest in `tx_hashes`; without putting the two back
  together, every mined receipt read as unanchored. A test holds it.

#### Tests

- `tests/test_chainfacts.py` (19 tests when this landed; 22 at `bf182a6`): the
  adapter's answers and refusals against a fake node on loopback, and the twelve checks run over the adapter.
- `tests/test_restore_check_cli.py` (7 tests): both chain sources through the
  command line, a disagreeing node, a node on another machine, a node that does
  not answer, and the argparse rules.

#### Not claimed

- No mainnet and no public network: the node in the evidence is a throwaway local
  testnet node.
- No third-party verifier and no sealing time.
- No amount the chain cannot show: every amount in a claim still says whether the
  chain shows it.

### the restore claim, 24 December 2026

#### Added

- `xzprv/backup/claim.py`: a restore claim sealed around a backup's bytes, in an
  envelope inside the container's authenticated plaintext. The container format
  does not change: it stays version 1 of the format other implementations write,
  a container with no envelope opens as before, and a changed claim is a container
  that does not authenticate. A claim that contradicts itself is refused, including
  a receipt at a height above the anchor it is anchored to.
- `xzprv/restorecheck.py`: twelve named checks comparing a sealed claim, a
  restored wallet and a chain, each with a sentence saying what it proves. The
  chain interface is a block's hash by height and the transactions in it; no
  balance is asked of a chain, because a chain does not have one to give.
- `xzprv backup seal --claim`, `xzprv backup open --claim-out`, and a new
  `xzprv backup restore-check` command over a container, a restore report and a
  recorded chain. The command reads its container through
  `container.read_container_file`, the guard `open` and `describe` use, so a
  hostile file is refused from its directory entry here too; that reader was
  private and is now public for the second caller.
- `docs/restore-claim.md`: the claim, the checks, and what the whole thing proves
  and does not. `docs/quantum-phase-plan.md`: the phase plan for the track, with
  each stage's deliverable, what it refuses to claim, and what to cut first.
- `scripts/restore_claim_demo.py` and `evidence/restore-claim-demo.json`: the flow
  end to end over a synthetic wallet and a recorded chain. The evidence file says
  in its own fields that it is synthetic, that no funds exist and that no node was
  contacted.

#### Tests

- `tests/test_restore_claim.py` and `tests/test_restorecheck.py`, 54 tests when
  this landed (61 at `bf182a6`): the
  claim's refusals, the envelope's, and one negative control per check - a
  tampered container, another key, a wrong-offset restore, an address at the wrong
  index, a receipt at another amount, a receipt that is not in the block at its
  height, a chain that shows another hash, a restore scanned short of the anchor, a
  claim that omits a funded address, and a network mismatch. The suite fails if a
  check runs without a sentence saying what it proves, or a sentence outlives its
  check.

#### Not claimed

- No live node: the chain in the tests and in the evidence is a record. Wiring the
  same interface to a daemon is the next step.
- No amount on a mature chain: amounts there are the wallet's decryption, every
  claim entry says where its amount came from, and the report never calls a
  decrypted amount a chain fact.
- No sealing time: the anchor proves which block a claim is about, not when it was
  written.
- Nothing post-quantum: the claim and the check contain no primitive, which is why
  a change of cryptographic direction does not reach them.

## v0.4.3 - 23 December 2026

v0.4.3 fixes the polyseed mask salt and the three security findings the December
review left open, and adds the polyseed evidence path, the workflows that run it,
and the documentation that says what it does and does not prove.

### Fixed

- `xzprv/seedformats.py` derived the polyseed passphrase mask with a 15-byte
  salt where upstream uses 16. A wrong salt still yields a stable mask, so
  nothing failed: every polyseed this build encrypted or decrypted produced a
  different secret from the reference implementation. An internal review of
  the evidence chain found it on 22 Dec 2026, and the fix carries a test that
  holds the mask to the reference. Commit `ecb7d37`.
- `backup open` now pins the container it opens: `--expect-fingerprint` refuses a
  mismatch before anything is written, and the fingerprint of the container that
  was opened is printed so the next open can pin it. Commit `ea2a546`.
- `open` now refuses a container larger than this build could have produced, from
  a `stat` before the file is read, and refuses to write over an existing
  recovery without `--force`. Commits `6d23959`, `9e7dc52`.
- The wallet directory and the engine console log are created owner-only, `0o700`
  and `0o600`, and a console log left by an earlier run is tightened when it is
  reopened. Commit `5380978`.
- Findings 6 and 7 are recorded in `docs/security-findings.md` as not defects in
  this layer, with their reasons. Commit `074d5f7`.

### Added

- `polyseed engine (monero master)` workflow: builds monero master, asks the built
  wallet RPC whether it reads a polyseed, then runs the restore matrix cell
  against a private chain (`scripts/polyseed_engine_probe.py`,
  `scripts/polyseed_matrix_cell.py`). Commits `ae1a409`, `feb5200`, `7150abc`,
  `35e182e`.
- `polyseed release cell` workflow: a weekly run of the matrix cell against the
  latest published monero release, downloaded from getmonero.org with its
  published hash checked. Commits `9c63d87`, `659eb51`, `eaeceff`.
- `scripts/two_wallet_check.py` and `evidence/two-wallet-legacy.json`: the same
  legacy seed derived by two independent implementations. Commit `70c2809`.
- `scripts/polyseed_release_cell.py`: the release-side cell, which reports the
  engine's refusal until a release reads a polyseed. Commit `9c63d87`.
- `CHANGELOG.md`, this file.

### Changed

- `docs/restore-matrix.md`: four cells with what each one proves, and the section
  that explains why no release fills the polyseed cell. Commits `f1f1d5c`,
  `2a77e93`, `c181ab7`, `1ab9b53`, `0c0e643`.
- `docs/status.md`, `README.md`, `QUICKSTART.md`, `docs/security-model.md`: a
  polyseed restore is impossible with any release and proven on a master build;
  v0.4.2 named as the tagged release. Commits `1d446f0`, `8e06012`, `d765e2f`,
  `3fdc474`, `b81d48a`, `c1508b6`, `1269e3a`.
- The matrix cell's JSON prints on the run summary whether the cell passes or
  fails, and the step keeps the cell's exit code. Commits `7150abc`, `35e182e`.
- `docs/restore-matrix.md` cites the green run by link (run 51113816599, monero
  master `83d90c7`) and adds the section on what the workflow proves and what it
  does not; `docs/security-model.md` states the Monero-only scope; `docs/status.md`
  and the `polyseed-master.yml` header name that run and link it. Commits
  `d366379`, `8724cb8`, `dca8794`.
- The workflow header records the runs the cell has been green in. Commit
  `8a22242`.
- Version 0.4.3 in `pyproject.toml` and `xzprv/__init__.py`, and the three places
  that named v0.4.2 as the current release (README, QUICKSTART, docs/status.md)
  now name v0.4.3. This release's own commit.

### Tests

- `tests/test_seedformats.py` names and documents what a wrong polyseed
  passphrase does at the format layer. Commit `8e73786`.

### Evidence

- Run 51113816599 of `polyseed engine (monero master)` on XZprv commit
  `7150abc`: nine
  checks true, status `pass`, on a private regtest chain of 100 blocks. The wallet
  created from a polyseed and the wallet restored from the same 16 words returned
  the same address, the same balance and the same 100 incoming outputs, and all
  three matched what the chain paid. `7150abc` is the XZprv head the workflow ran
  on, not the Monero commit it built: the workflow's own header names monero
  master `83d90c7`.
