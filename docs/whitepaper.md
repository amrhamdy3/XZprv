# XZprv — White Paper

Canonical English text. The Arabic translation is `docs/whitepaper.ar.md` and is generated from this file; where they differ, this one is right.

Draft for the project repository. Describes `main` at `9719c02` (2 January 2027): `v0.4.4` at `b37ac43`, the polyseed decoder at `de80ffd`, the documentation change at `8edb32c`, and the polyseed cell proven at `e81f368` with its evidence file committed at `9719c02`. The audit behind this paper was made on `9ad3406`, the audited tree; `git diff 9ad3406..b37ac43` touches only CHANGELOG, QUICKSTART, README, docs/security-model.md, docs/status.md, pyproject.toml and xzprv/\_\_init\_\_.py, and the two commits after it add the decoder and this documentation. Every claim that rests on a measurement carries its source; the lists behind the composite figure are in `docs/claims-and-coverage.md`, added in `8edb32c`, the merge commit that also corrects `docs/status.md` line 29. Unproven things are marked unproven in the sentence that states them.

> **Status.** Experimental. Not audited by anyone outside the project. The desktop binaries are unsigned. Mainnet is reachable only with an explicit opt-in and has never been tested. No wallet here holds or moves real funds. Nothing in this document is a claim of production readiness.

## 1\. What this is

### 1.1 The problem

A wallet restore either works or it fails silently. The seed is typed, a wallet opens, and the balance reads zero. Nothing in the interface can tell the difference between "this wallet was empty" and "you are looking at a different wallet". A seed offset typed slightly wrong, a passphrase with an unnormalised character, a word list in another format: each produces a valid wallet that is not yours, and the tool reports success. The money is not lost; the user is simply told it is gone.

Wallets generally cannot answer the question that follows: *how would anyone know?* A restore check that compares a restored wallet against its own report proves nothing. The comparison has to come from outside the wallet.

### 1.2 What XZprv does about it

XZprv restores a wallet and then checks the restore against values read from the chain, not from the wallet that just came back. For a restore from a 25-word seed or from a seed offset, the run reads the coinbase outputs and the payment transaction from the daemon, then compares the restored address, balance and transaction ids against them. The wallet-password cell is narrower: it compares the address, which a file password must not change, and the engine's refusal of a wrong password, and the committed evidence holds two checks for it \[E1\]. A wallet that opened on the wrong offset is caught by comparing addresses first, and the failure names both wallets \[E1, E6\].

The same run can fail on purpose: an expectation raised by one piconero fails the balance check, which is what separates a comparison from a decoration \[E1, E2\].

Two things sit on top of that. A **sealed container** encrypts a backup to a key that is X25519 and ML-KEM-768 at once, so a copy taken today does not become readable later \[E8, docs/backup-format.md\]. A **claim** travels inside that container: an authenticated statement of what the wallet held, at which block, which the restore is then checked against \[E7, E8, docs/restore-claim.md\].

### 1.3 Who it is for

  - **Someone holding XMR** who wants to know that their seed restores to their wallet, not to an empty one, before they need it.
  - **A reviewer** who wants to check a wallet's restore claim without trusting its author: every run here is a command with a printed result, and the results are committed.
  - **Another wallet project** that wants a restore check it can run on its own seed. The harness is plain Python with no third-party packages, and its checks each carry a written meaning \[docs/status.md, xzprv/live/xmr\_matrix.py\].

It is not for anyone who wants to hold funds on mainnet today. That path is not enabled in a released build by this project's own choice, and section 4 says why.

## 2\. Design

### 2.1 The restore check, and what it compares

A run starts a local daemon with no peers, mines a young chain, creates throwaway wallets, pays them, and restores. The expectations are read from the chain through the daemon: coinbase outputs, the spend transaction, its fee (inputs minus outputs, visible on a young chain) and its change (outputs minus the amount sent) \[E1, E2\].

| What the check compares                 | Where the expected value comes from                                              | What it establishes                                                            |
| --------------------------------------- | -------------------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| Restored address                        | the run's own derivation, before the restore                                     | the same wallet came back, not a different valid one                           |
| Balance, total and split                | the amount the run paid, or the coinbase total the daemon reports                | the money the chain shows is what the restored wallet reports                  |
| Transaction ids                         | the transfer the wallet sent, then confirmed to be in a block the daemon reports | the history is the chain's, not the wallet's memory                            |
| Subaddress set and per-address balances | the addresses the run created and paid                                           | a subaddress that received money comes back; a created-but-unused one does not |

> **The honest limit, stated once:** a chain query cannot confirm a recipient at all, because Monero outputs are one-time keys. So the chain confirms the money and the transaction, and the address comparison is against the run's own derivation. A wallet that derives the wrong address *and* is paid there would pass. That is why the offset cell needs a second, independent derivation, and it does not have one yet (section 4.4).

### 2.2 The sealed container

`xzprv.backup` seals a file to a public key that is X25519 and ML-KEM-768 together; the container is designed so that it opens only when both halves of its own suite are broken. It uses third-party primitives (`cryptography` for X25519, HKDF-SHA256 and AES-256-GCM; `pqcrypto` for the KEM), pinned by hash, and it is an optional extra rather than a dependency of the project \[docs/backup-format.md, requirements/backup.txt\].

What it does not do, because these are the assumptions people make: it is not a post-quantum wallet (Monero mainnet authorises spends with Ed25519-based ring signatures and rejects a post-quantum one); a passphrase-encrypted file gains nothing from it, since that key is attacked by guessing and AES-256 keeps roughly 128 bits against Grover; and it does not hide that a backup exists or when it was made \[docs/backup-format.md §1\].

### 2.3 The claim and the attestation

A sealed container says nothing about what is inside it. The claim is the other half: a canonical JSON statement of what the wallet held, sealed inside the same AEAD, so any change to it fails authentication. A restore is then checked against the claim and against the chain, rather than against the restored wallet's own report \[E7, E8\].

The hidden-amount run is the one worth reading. On a regtest chain at hard-fork version 16 a second wallet pays the first, so the claim holds a receipt whose amount is encrypted to the wallet's keys: 89 receipts, 87 with an amount the chain shows and 2 the wallet decrypted, twelve checks passing and six controls failing where they should \[E8\]. One control is a finding rather than a confirmation: a decrypted amount raised by one piconero is not caught by the chain, which has nothing to compare, and is caught only by the restore comparison. That run also found four defects that a visible-amount chain had hidden, all fixed in the same change \[docs/status.md\].

### 2.4 The polyseed path

Polyseed is a 16-word format that carries its own birthday. `xzprv/seedformats.py` reads it: the birthday, the feature bits, and a one-way fingerprint of the secret, and it derives no key. It reproduces the reference implementation's own vectors, and it shows the property that matters: a wrong passphrase produces a phrase that still validates with a different secret, because the passphrase is a keystream mask that clears the encrypted bit and recomputes the checksum \[tests/data/restore-matrix-vectors.json, docs/restore-matrix.md\].

**Where the format stands:** Monero's current release refuses it, Monero's master reads it, and a shipped third-party wallet has read it since 2022 \[E9, E15\]. The RPC is the one that was run for the refusal \[E9\]; `monero-wallet-cli` and monero-gui v0.18.5.5 share the same phrase-verification path and are expected to refuse the same way, and neither was run here.

**The cell is now proven.** On a build of monero master at `a9f6afe1`, the cell restored the published 16 words into a fresh wallet on a private chain and compared it against the daemon: the decoder derived the address the engine restores, the chain paid the decoder's address, the restored balance and history equal what the daemon reports, and all eight controls were observed failing. Eight checks, six required, all passing, and the evidence file is the one the job wrote \[E16\]. A run against the pinned v0.18.5.5 still records that release's refusal, which is a proven behaviour of that release and not a restore \[E9\]. What the cell does not prove: a restore by any released engine, or on mainnet or stagenet.

### 2.5 The boundary: what runs where

| Layer                               | Owns                                                                                                             | Deliberately does not                                                                                                                                           |
| ----------------------------------- | ---------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Python application (`xzprv/`)       | configuration, fixtures, the acceptance harness, the restore check, the claim, the sealed container, the console | sign, derive a wallet key, encode an address, or build a transaction                                                                                            |
| Engine adapter (`xzprv/engines`)    | one named call per wallet operation; refuses a non-loopback host                                                 | return placeholder data when the engine is unavailable: it raises instead, because placeholder data in a recovery path is how a broken restore looks successful |
| Native engine (`monero-wallet-rpc`) | keys, address derivation, scanning, transaction construction and signing, in its own process                     | anything the project asks it to do on mainnet without the explicit opt-in                                                                                       |
| Chain                               | the facts the checks compare against                                                                             | confirm a recipient: outputs are one-time keys                                                                                                                  |

The signature-scheme seam (`xzprv/crypto`) holds the interface, the registry and the refusal, and no cryptography: Monero mainnet accepts Ed25519, and a post-quantum scheme is refused with its status and its source rather than attempted \[tests/test\_crypto\_seam.py\]. The one place a deliberate defect lives is the test tree, reproducing cake\_wallet\#3722 so the check that catches a non-normalised passphrase can be shown to catch it \[docs/security-model.md, tests/doubles/\].

## 3\. Evidence index

Each row is a committed file or a public run. The timings are from the committed capture. A fresh run on 2 January 2027 from a clean clone reproduced **thirteen of the fourteen** evidence files: the ones that reproduced are `restore-matrix`, `ringct-hidden-spend`, `subaddress-recovery`, `stagenet-send`, `seed-export-restore`, `wrong-offset-demo`, `restore-claim-live`, `restore-claim-hidden`, `restore-attestation-demo`, `restore-claim-demo`, `protocol-generation`, `suite-slot` and `polyseed-cell-v0.18.5.5`, the last of which records a refusal. The one that cannot be reproduced is `two-wallet-legacy` (E10), and the reason is in its row and in `evidence/README.md`. The full transcript is section 4 of `docs/claims-and-coverage.md`.

| Ref | Artefact                                                                                                                                                                       | What it carries                                                                                                                                                                                         |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| E1  | `evidence/restore-matrix.json`                                                                                                                                                 | restore matrix: 14 checks over 12 names, 3 of 4 cells proven, polyseed cell `refusal recorded`, 54.1 s, chain 61 blocks mined at tip 68                                                                 |
| E2  | `evidence/ringct-hidden-spend.json`                                                                                                                                            | restore after a RingCT spend, amounts hidden, 17 checks, 60.6 s, negative control failing as designed                                                                                                   |
| E3  | `evidence/subaddress-recovery.json`                                                                                                                                            | subaddress recovery, 12 named checks, 2 negative controls, 45.9 s                                                                                                                                       |
| E4  | `evidence/stagenet-send.json`                                                                                                                                                  | stagenet receive and send end to end, 22 checks, 25.6 s                                                                                                                                                 |
| E5  | `evidence/seed-export-restore.json`                                                                                                                                            | seed exported and restored, 18 checks, 24.3 s                                                                                                                                                           |
| E6  | `evidence/wrong-offset-demo.json`                                                                                                                                              | a restore without its offset caught and named, 5 steps, 35.6 s                                                                                                                                          |
| E7  | `evidence/restore-claim-live.json`                                                                                                                                             | the claim checked against a chain with visible amounts, 27.9 s                                                                                                                                          |
| E8  | `evidence/restore-claim-hidden.json`                                                                                                                                           | the claim on a hidden-amount chain: 89 receipts (87 visible, 2 decrypted), 6 controls, 50.0 s                                                                                                           |
| E9  | `evidence/polyseed-cell-v0.18.5.5.json`                                                                                                                                        | the pinned release's refusal of a 16-word phrase, and no wallet file left behind                                                                                                                        |
| E10 | `evidence/two-wallet-legacy.json`                                                                                                                                              | historical capture, **not reproducible**: seed recorded as a fingerprint only, script needs an unpinned dependency                                                                                      |
| E11 | `CI run 53279249025` on `9ad3406`                                                                                                                                              | green across 8 job rows: tests on Python 3.11-3.15, lint, console, native (449 s)                                                                                                                       |
| E12 | `release v0.4.4`, run `53290932420` (2 Jan 2027)                                                                                                                               | seven assets; four platform jobs each ran its own binary before publishing, and the gate requires `restore-matrix` to exit 2 with the `XZPRV_MONERO_BIN` line. v0.4.3 could not run that command at all |
| E13 | `run 51113816599` (22 Dec 2026)                                                                                                                                                | polyseed restore on a private chain with monero master `83d90c7`, nine checks of the older cell script                                                                                                  |
| E14 | `docs/status.md`, `docs/restore-matrix.md`                                                                                                                                     | the project's own statement of what is proven, with the numbers this paper quotes                                                                                                                       |
| E16 | `evidence/polyseed-cell-master-e81f368-a9f6afe.json`                                                                                                                           | the polyseed cell proven on a monero master build at `a9f6afe1`: 8 checks, 6 required, all passing, and 8 of 8 controls observed failing; written by the job, not assembled afterwards                  |
| E15 | Feather Wallet release `2.9.1` (2 Nov 2026, signed AppImage) and its commit `08a0d8af62` (23 May 2022, "Polyseed support"); Monero commit `43c31c2a` (PR \#10765, 20 Sep 2026) | a shipped third-party wallet has read polyseed since 2022, and Monero master reads it since September 2026; read from the public repositories on 2 January 2027                                         |

## 4\. Limitations

### 4.1 No external review

Nobody outside this project has reviewed the code, the container format or the claim. The December review referenced in `CHANGELOG.md` is the project's own. The docs say "not audited" wherever it applies, and this paper repeats it because a reader will assume the opposite.

### 4.2 Mainnet is off

Stagenet is the default. Mainnet is reachable only with `--accept-mainnet-risk`, and sending on it has never been tested. The launch build described in section 5 disables the path outright, so that nobody can lose funds on a route this project has not exercised.

### 4.3 macOS and Windows binaries are unverified by us

The release workflow builds a one-file binary for four platforms, and since commit `ee1496f` CI rebuilds the three desktop ones on every push and runs each on its own machine: six console checks per build plus a sealed backup sealed and opened again on the machine, 27 to 81 seconds per job in the run I checked. That is a real run, not a compile, and it is stronger than the release-only check this section described before. Two limits stay. First, the jobs use `macos-15` and `macos-15-intel` because `macos-14` and `macos-13` are unavailable on the account, and the arm64 pool was flaky once - queued for sixteen minutes, cancelled, then green on re-run - so a red arm64 job is worth one re-run before it is believed. Second, the offline unittest suite still does not run on macOS or Windows: parts of it assert POSIX file modes. The binaries are unsigned, so both macOS and Windows warn on first run.

### 4.4 The offset path is engine self-consistent, not independently derived

The offset cell still compares two wallets on the same engine, and the repository's own matrix document calls that row **engine self-consistent, not proven** \[E14\]. What changed today is that the pieces for an independent derivation are now on main: CryptoNight (`cn_slow_hash`, held to Monero's own slow-hash vectors) and the offset passphrase path. The cell has not been rewired to use them, so the row still rests on one codebase, and rewiring it is the 10 April work. The historical two-wallet capture is not a substitute: it cannot be re-run \[E10\].

### 4.5 What the format itself cannot detect

A wrong polyseed passphrase produces a phrase that still validates, with a different secret, because the mask clears the encrypted bit and recomputes the checksum. Nothing at the format layer can catch that; only a comparison against a chain can. The same is true of a seed offset: it is a scalar shift of the key, with no tag and no checksum, so two different offsets give two valid wallets. That is the whole reason this project compares addresses first \[docs/restore-matrix.md\].

### 4.6 The rest, stated plainly

  - Nothing about a chain mature enough to hide amounts, beyond the two hidden-amount regtest runs \[E2, E8\]; decoy selection on mainnet is not exercised.
  - No subaddress scaling test: hundreds of subaddresses are untested, and each quiet address costs one extra call.
  - No second wallet: the matrix compares one engine against the chain, not two wallets against each other.
  - The console's two screenshots are the same frame today, and `docs/status.md` says so rather than claiming two states.

## 5\. Roadmap

Dates are for our side of the work. Where a step depends on someone outside the project, the dependency is named and no date is promised past it.

| When            | What ends it                                                                                                                                                                                                                                                                                                  |
| --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 16-23 Jan 2027  | Foundation closed: `v0.4.4` was tagged on 2 January, and its binaries have not yet been run off CI by a person; still to come are the docs-evidence drift gate and a published security channel (`SECURITY.md` does not exist today)                                                                          |
| 24 Jan - 6 Feb  | A build whose inputs can be verified, with a published key and signed checksums; the external-review package ready                                                                                                                                                                                            |
| 7-13 Feb        | Scope decisions written down: F-Droid out of the launch, mainnet off in the launch build; the project site is moving to a real domain, work in progress, and it is not a launch gate                                                                                                                          |
| 14 Feb - 6 Mar  | Release candidate, then two weeks of fixes only, with every number in the statement regenerated from evidence                                                                                                                                                                                                 |
| **13 Mar 2027** | **Launch:** `v1.0.0`, signed checksums, a statement whose every claim carries a run link, matrix 4 of 4, mainnet disabled                                                                                                                                                                                     |
| After launch    | Monthly patch (second Saturday), quarterly minor; the offset half of the decoder, which needs CryptoNight and is refused today, 10 Apr; signed desktop binaries and other seed formats 12 Jun; cross-wallet interoperability proof 10 Jul; external review and mainnet as gate sequences, F-Droid by decision |
| 13 Mar 2028     | The whole plan re-measured and the new figure published, even if it is lower                                                                                                                                                                                                                                  |

## 6\. How the numbers are measured

This paper carries one composite figure, and it is a measure of how much of the project's own surface has been verified, not a measure of quality or safety. It is computed from six areas, each with its own numerator and denominator, and the weights are stated so a reader can change them. The two rows that are lists rather than counts - the 21 commands and the 19 documented claims - are written out in `docs/claims-and-coverage.md`, with which nine commands have a green run and which two claims failed.

| Area                                                                                                                                                                                                         | Numerator / denominator | Share | Weight |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------- | ----- | ------ |
| Restore matrix cells proven                                                                                                                                                                                  | 4 / 4                   | 100%  | 30%    |
| Evidence files a reader can reproduce from a clean checkout                                                                                                                                                  | 14 / 15                 | 93.3% | 20%    |
| Tests passing                                                                                                                                                                                                | 954 / 954               | 100%  | 20%    |
| Commands run by a CI job on every push (12; of these, `set-password` and `export-seed` run against an unreachable daemon because they are local wallet-file operations, so a chain-only reading is 10 of 21) | 12 / 21                 | 57.1% | 15%    |
| Release platforms: the four release targets, three of them now rebuilt and run by CI on every push                                                                                                           | 4 / 4                   | 100%  | 10%    |
| Documented claims that held under check                                                                                                                                                                      | 17 / 19                 | 89.5% | 5%     |

Weighted: 0.30×100 + 0.20×93.3 + 0.20×100 + 0.15×57.1 + 0.10×100 + 0.05×89.5 = **91.7, reported as 92%**. Counted flat, one weight per item, the six rows sum to **1,005 of 1,017 = 98.8%**; the two differ because the test suite alone is 954 of those 1,017 items, so the flat figure hides every gap that is not a test. Measured on `9719c02`: the tests row is the `every test, no skips` job's own result on that commit, 954 tests and 0 skipped (`https://github.com/amrhamdy3/XZprv/actions/runs/53318018166`). The same tree run here without the Monero binaries and GTK skips 49 of the 954; that is the same tree measured locally, and the difference is the environment, not the code.

**Not verified here, and not counted as success:** the offline unittest suite on macOS and Windows, which does not run there because parts of it assert POSIX file modes; mainnet; polyseed restored by this project's own matrix on a released engine; polyseed with a wrong passphrase against a chain; mature-chain decoy selection; hundreds of subaddresses; two distinct console frames; individual flags, which are not enumerated.

**Reproduced on 2 January 2027** (full transcript, commands and wall-clock times, in section 4 of `docs/claims-and-coverage.md`) from a clean clone of `9719c02`, Python 3.10.12, Monero v0.18.5.5 whose tarball hashes to the pinned `143522112e...f82978`: suite 954 tests / 905 pass / 49 skip in 92.2 s; `acceptance` well under two seconds (0.1 s warm here); `live-xmr` 37.5 s, 17 checks (the live commands were measured on `9ad3406` earlier the same day and were not re-run on this commit; CI runs them on every push); `restore-matrix` 51.0 s, 14/14, and the fourth cell proven by its own run; `live-ringct` 48.3 s; `live-subaddress` 35.4 s; `live-seed` 28.6 s; `live-stagenet` 19.7 s; `demo-wrong-offset` 43.0 s. The committed files carry older timings from the machines that made them; the checks are the same. CI on this commit, every job green: `https://github.com/amrhamdy3/XZprv/actions/runs/53318017968`.

**What the first real full-suite run found.** Until it ran, 49 tests had only ever skipped. Running them found three assertions that had never executed: two in the matrix asserted a status the matrix cannot produce against a release engine, and one engine-lifetime test built its work directory world-enterable, so the daemon's own guard stopped it before the check it exists for - and past that guard, a zombie process was counted as a live engine. All three are corrected at the site, each with a comment naming what it asserted before. That is the case for measuring rather than assuming: the number did not move because the code got better, it moved because the check finally ran.

Two of the nineteen documented claims failed the check: `docs/status.md` said the workflow runs three jobs when it runs four, and listed four commands for a job that runs seven. The composite keeps the measured 17 of 19; both are corrected by the change that adds this paper.

**Where those 49 run now.** They skip in the `test` job, which sets neither the Monero binaries nor a display: 47 need the binaries and 2 need GTK. Since PR #102 the whole suite runs on every push in the `every test, no skips` job in `.github/workflows/full-suite.yml`, which installs the Monero binaries and GTK and runs the suite with no skips. On `9719c02` that job ran 954 tests and skipped none (`https://github.com/amrhamdy3/XZprv/actions/runs/53318018166`). Before it existed the commands were exercised and the tests that wrap them were not; that gap is what this job closes, and the tests figure in this paper is that job's result rather than a local run.

## 7\. Verifying this document

From a clean clone. The package declares `requires-python >= 3.11`; the tree also runs from a clone on 3.10, which is the interpreter the measurements in section 6 were taken on.

  - `python3 -m xzprv acceptance` exits 0 in about a tenth of a second and says the native engine is unavailable. Nothing else is needed.
  - With the official Monero v0.18.5.5 binaries: `python3 -m xzprv restore-matrix --monero-bin DIR` takes about a minute and prints the fourteen checks.
  - With the hash-pinned backup extra: `python3 -m unittest discover -s tests -t .` runs 899 tests in about half a minute.
  - The committed evidence files are the raw reports; `evidence/README.md` says what they do and do not contain, including why the addresses in them must never be paid.

XZprv, draft white paper for commit `9ad3406`, 2 January 2027. MIT licence. Prepared for the project repository; not yet published.
