# Status, 13 Dec 2026 (milestone 4)

This file separates what was actually exercised from what is still only planned.
Nothing in this repository is production ready, and no wallet holds or moves
real funds.

## Verified in this milestone

| item | evidence |
| --- | --- |
| native XMR recovery after a real spend, including the change output | `python3 -m xzprv live-xmr`: the official `monero-wallet-rpc` 0.18.5.5 restores a wallet that mined and then spent on a throwaway local testnet chain; 17/17 harness checks pass, with balance total and split reproduced exactly from chain arithmetic |
| the expected values come from the chain, not the wallet | the run reads coinbase outputs, the spend transaction, its fee (inputs minus outputs, both visible on this young chain) and its change (outputs minus amount sent) through the daemon, then compares |
| the check can fail | the same run repeats the recovery with an expectation one piconero too high and the harness reports `fail` on `balance_total_matches` |
| the native proofs are reproduced by CI, not restated | `.github/workflows/ci.yml`, job `native XMR proofs (Monero binaries)`: downloads Monero v0.18.1.0 from downloads.getmonero.org, verifies binaryFate's signing key (fingerprint 81AC591FE9C4B65C5806AFC3F0AF4D462A0BDF92) and the GPG signature on getmonero's signed hash list, cross-checks the current v0.18.5.5 Linux x64 binary against that list, then runs `live-xmr --blocks 70`, `live-ringct` and `live-subaddress` on the runner: all three pass, 17/17 harness checks each for the first two and the subaddress set plus per-address balances for the third. The transcript is the `native-xmr-transcript` artifact and the verdict is on the run summary. Green run: https://github.com/amrhamdy3/XZprv/actions/runs/49250126153 (2m51s). v0.18.1.0 is no longer in the signed list, which only ever carries the current release, so its tarball is checked against the SHA256 pinned in this file, taken from that list while it was current |
| the ZEC proof is reproduced by CI too | `.github/workflows/ci.yml`, job `ZEC address derivation (zingo-cli)`: builds `zingo-cli` from zingolabs/zingolib at tag `zingolib_v8.0.0` (there is no published release asset to fetch), derives the address for a public BIP-39 English test vector with `--chain mainnet --birthday 3400000`, and runs the ZEC engine twice: against the address recorded in `evidence/zec-live-acceptance.json` (must pass, and it reproduces that exact address, `u1y2z9wqt9du4stq2keex78l4vvlkfh3c0n7le0pz80lc4ttcuz5h9qyts73awns77lkgw8zy67qwf0s86rauwg6e9wz7te7yf6vxjtk5g`, in a different environment from the session that recorded it) and against the same address with one character changed (must fail on `primary_address_recovered` and `address_set_matches`). Green run: https://github.com/amrhamdy3/XZprv/actions/runs/49255597557; transcript artifact `zec-transcript`. **Balances, history and sync are not covered**: they need a lightwalletd indexer and the job runs offline, so those claims stay unproven |
| RingCT: recovery after a spend whose amounts are **hidden** | `python3 -m xzprv live-ringct`: on a local `monerod --regtest --offline` chain at hard-fork version 16, a RingCT spend (`rct_type` 6, both output amounts encrypted, fee public) is made, the wallet is restored from its seed, and the same harness passes 17/17 |
| the change is proven by being spendable, not by reading its amount | after the restore, a second restore from the same seed sweeps the change to a third wallet, which then reports `change - sweep fee`; that number is compared, not assumed |
| a hidden-amount run can fail | the same run repeats with an expectation one piconero too high and the harness reports `fail` on `balance_total_matches` and `balance_split_matches` |
| the run refuses a chain it did not expect | `check_chain` refuses a daemon that answers with another network, a chain below the RingCT fork, a disabled fork table, an empty chain, or a payload with those fields missing. Eight tests in `tests/test_fail_closed.py` drive it with hostile payloads, so a wrong chain stops the run instead of producing a green tick |
| the chain, not the wallet, supplies the expectations | block coinbase outputs (reward plus the fees that block collected), transaction ids and the public `rct_signatures.txnFee` are read through the daemon; on the hidden-amount run the miner of the spend's block also collected the fee, so coinbase outputs exceed reported emission by exactly that fee (9,938,400,000 piconero on the recorded run) |
| the run's raw evidence | `evidence/ringct-hidden-spend.json`: status `pass`, 29s wall clock, 6 chain checks, 17 harness checks, negative control failing as designed |
| subaddress recovery, checked by the harness itself | `python3 -m xzprv live-subaddress`: on the same local RingCT chain, two subaddresses are created and a **second wallet pays into the first one**. The engine adapter now enumerates the wallet's addresses (`get_address` with an account index) and reads the balance behind each one, so the harness's own `address_set_matches` and `address_balances_match` checks see subaddresses: 2 addresses declared, 2 recovered, per-address balances matching (10,000,000,000,000 piconero on index 1, two payments of 5 trillion), total matching, and one incoming transfer attributed to index 1. The run then pays that same subaddress a second time on purpose, so the disclosure check fires on a real reuse event (`reuse_warning_fires_on_a_real_second_payment`) and stays quiet on the fresh receipt (`a_fresh_receipt_is_not_warned_about`) |
| an unused subaddress is not invented | before the restore the wallet knows 3 addresses (primary plus two created), after it knows 2: only the primary and the subaddress that actually received something come back. A created-but-unused subaddress is wallet-file metadata, like a label. The run reports the counts rather than assuming the set is fully recoverable |
| subaddress negative controls | a balance one piconero too high fails `per_subaddress_balances_match` and `total_matches`; a payment expected on the wrong subaddress fails `payment_is_on_the_expected_subaddress` |
| labels do not survive a restore | the restored wallet has the same addresses with no labels (`invoice-1`, `invoice-2` become empty): labels are wallet-file metadata, not seed material, exactly like an unused subaddress. The run reports this rather than assuming otherwise |
| the subaddress run's raw evidence | `evidence/subaddress-recovery.json`: status `pass`, 25s wall clock, 9 wallet checks, 2 negative controls, acceptance harness 17/17 |
| disclosure warnings before an operation | `python3 -m xzprv exposure --receipt ADDR --previous-receipt OLD --view-key full` names what an operation would reveal: address reuse, exporting an address that already has history, and sharing a view key (full or scoped, which always warns because a view key reads every payment it covers). Fourteen tests in `tests/test_exposure.py`, including the cases that must warn |
| quantum readiness, honestly stated | `docs/quantum-readiness.md` says what Shor and Grover break, why a privacy coin carries harvest-now-decrypt-later exposure beyond theft, that neither XMR nor ZEC is post-quantum today, and what this build can and cannot do about it. The hybrid prototype itself lives in a separate private repository and is not part of this one |
| ZEC recovery through a separate engine process | `xzprv/engines/zec_process.py` runs `zingo-cli` as a child process and parses what it prints: `addresses` works offline, so the check it can answer without a network is "does this seed derive this address". **Verified against the real binary**: a separate task ran this adapter against zingo-cli built from zingolib v8.0.0 (commit 81d79977), binary sha256 `45f8766557dfd0eddb20f09d9459727c1a8b79cdf0d526ba8b8c45caebcb39fd`, 87,802,480 bytes, version line `Zingo CLI 0.1.1`, run with `--chain mainnet` and birthday 3400000. Two public BIP-39 English test vectors (never a user or donation seed): the correct fixture passes all 17 harness checks, the deliberately wrong fixture fails on `primary_address_recovered` and `address_set_matches`, and the two seeds derive different addresses. Balances and history came back empty because no indexer was configured, and the adapter reported zero rather than inventing one. Twenty-two tests drive it locally with a stub engine, including two regression tests for a defect the real run exposed: the adapter defaults to `--chain testnet`, where the binary prints `utest1...` addresses, and the pattern used to accept mainnet forms only, so `python3 -m xzprv acceptance` failed with "printed no address this adapter recognises" while the engine was working; `python3 -m unittest tests.test_zec_process`; `evidence/zec-live-acceptance.json` |
| CI on every push | `.github/workflows/ci.yml` runs on every push and pull request across Python 3.10 and 3.12: the check catalogue, the offline suite, `make security`, and `python3 -m xzprv acceptance`. The live XMR checks need the official Monero binaries and print a skip when `XZPRV_MONERO_BIN` is unset, which is how they run in CI; the Actions tab of the repository; `.github/workflows/ci.yml` |
| a tagged release with checksums | **v0.2.1 is published**: <https://github.com/amrhamdy3/XZprv/releases/tag/v0.2.1>. The notes carry the measured counts and the SHA256 of both source archives, re-measured inside the tagged archive: 19 named checks, 139 tests with 5 skipped, acceptance exit 0. v0.1.0 was the first tag (commit `c28ee8c6`, 135 tests). `.github/workflows/release.yml` builds the same way on a future tag; `RELEASING.md` is the page a stranger follows |
| prebuilt binaries for four OSes | the `release` workflow builds a one-file binary with PyInstaller for Linux x86_64 (ubuntu-22.04), Windows x64 (windows-2022), macOS arm64 (macos-15) and macOS x86_64 (macos-15-intel), stamps the version with the short commit before building, and then **runs each binary on its own machine**, grepping its output for `build commit <sha>`, `summary: mock 2 pass / 0 fail`, an `unavailable` engine line and `19 named checks`. A green job therefore means the binary executed there, not that it compiled. The publish job collects the wheel, the sdist and the four binaries, writes `SHA256SUMS.txt` over all of them and attaches them. Green run: https://github.com/amrhamdy3/XZprv/actions/runs/49263270080; release https://github.com/amrhamdy3/XZprv/releases/tag/v0.2.2. The Linux binary was also downloaded and run here in an empty directory: it printed `XZprv 0.2.2 (build commit e9a5df7)`, reported every engine unavailable with its reason, ran the harness and exited 0. The binaries are unsigned, so macOS Gatekeeper and Windows SmartScreen may warn on first run |
| disclosure warnings in the console | the console prints the disclosure section under every run: a fresh receipt, a reused address, an address export with history behind it, and the standing view-key warning. The logic is `xzprv.exposure.console_lines`, pure and tested without GTK, and the console calls it; `python3 -m unittest tests.test_exposure`; `tests/test_exposure.py` |
| the command a stranger runs first | `python3 -m xzprv acceptance` exits 0 on a clean checkout. The shipped fixtures reference their test seeds through the environment (`env:XZPRV_ZEC_TEST_SEED`, `env:XZPRV_XMR_TEST_SEED`) instead of carrying one inline, so nothing fails on a missing variable: the native engines report themselves unavailable and the mock engines pass. A synthetic fixture is never paired with a native engine, because placeholder addresses are not evidence for one, and that is reported as unavailable rather than silently skipped. Tests in `tests/test_shipped_fixtures.py` hold the shipped set to the rule the adapters enforce; `python3 -m xzprv acceptance`; the summary line of that command |
| the chain is configuration, not code | the ZEC engine takes its chain from an explicit argument, then `XZPRV_ZEC_CHAIN`, then the default `testnet`; a fixture may name its own `chain` and is then exercised exactly as written, so a mainnet or regtest vector needs no code edit. The chain actually used is recorded in the snapshot notes; `python3 -m unittest tests.test_zec_process`; `tests/test_zec_process.py` |
| ZEC is for test vectors only, enforced | the fixture must reference its seed as `env:NAME` and `NAME` must contain `TEST`; any other name is refused before the engine starts, because zingo-cli takes the seed on its command line where another local process can read it. A real wallet seed therefore has to be placed in a variable deliberately named as a test seed, which is a decision and not a slip; `python3 -m unittest tests.test_zec_process`; `tests/test_zec_process.py`, `README.md` |
| what the ZEC process boundary does not protect | `zingo-cli` takes the seed as `--seed` on its command line, so another local process can read it from the process list while a run is live. That is a real weakness of this route and it is stated in the module and in `docs/threat-model.md`; this build only ever uses throwaway test seeds |
| every named check has a stated meaning | `xzprv checks`, plus `tests/test_checks.py`, which fails if a check ships without a description or a description outlives its check |
| one command line runs everything | `python3 -m xzprv {checks,acceptance,live-xmr,ui}`; `tests/test_cli.py` exercises the wiring |
| the console shows the real verdict and paints the chosen asset | screenshots at 900x800 for the initial state, an XMR run and a ZEC run, captured from the X server by `scripts/capture_ui.sh` |
| the console can start the live check itself | the button runs the same `xzprv.live.xmr_testnet.run` the CLI uses, in a worker thread. **Known environment limit:** on this 1 GB machine the window has not survived a full live run long enough to paint the result. The check reaches `pass` in the log about 22 seconds in, then the app process stalls before the result is drawn; the same code path in the CLI finishes in 24s (no spend) or about 45s (with the spend). The native path's evidence is therefore the CLI run, not a screenshot. On a machine with more memory, capture it with `python3 -m xzprv ui --auto --only-live` under `scripts/capture_ui.sh` |
| the wallet build matters for a local hidden-amount chain | the wallet in Monero **v0.18.5.5 cannot scan a regtest chain**: it answers every refresh with `Unexpected hard fork version v16 at height 1` (upstream monero-project/monero#8600). The run above pins the **v0.18.1.0** wallet and daemon, whose tarball SHA256 `9318e522a5cf95bc856772f15d7507fdef2c028e01f70d020078ad5e208f1304` matches the hash on the official release page. That pin is a testing detail, not a recommendation |
| the chain is isolated and leaves nothing behind | `--testnet --offline`, random loopback ports, no peers; the run deletes its data directory and the adapter deletes the wallet file it restored |

139 tests (134 run without a Monero install, 5 skip unless `XZPRV_MONERO_BIN`
is set), Python 3.10.12, Linux, no third-party packages in the harness.

## What this milestone established about the engine

- A spend is reported as **one outgoing row**. `get_transfers` and
  `get_transfer_by_txid` do not surface the change output as its own history
  row, so change is verified through the balance here, and the synthetic
  fixture keeps covering the row-level change path.
- A young local chain runs on an early hard fork, so amounts are visible and the
  change is readable directly from the transaction. On a mature chain amounts
  are hidden and this build has not verified change there.
- `monerod` only accepts mining commands from its console when the interactive
  console is running, and `get_info` reports a block count while `get_block`
  takes a block height.

## Not done, and not claimed

- ZEC beyond address derivation. The engine runs as a separate process and the
  address check is proven against the real binary on testnet with public test
  vectors; funds, chain sync, a recovered balance and a recovered history with
  activity are not, because no indexer was configured and no funds exist.
- A production ZEC hand-off. zingo-cli takes the seed on its command line, so
  this adapter is for test vectors only and refuses a seed variable not named as
  a test seed; a real wallet needs a route that keeps the seed off the command
  line, and this build does not have one.
- ZEC balances and history: the process adapter reads addresses only, because balance and history need an indexer; nothing is invented when there is none.
- Subaddress scaling: the adapter asks the wallet for the balance behind each
  address the account-wide balance list omits, which is one extra call per quiet
  address. A wallet with hundreds of subaddresses is untested.
- Ring signatures against a mature chain: the hidden-amount run builds rings
  from decoys on its own tiny chain, so decoy selection on mainnet is not
  exercised, and the change's *value* is still never read off a RingCT chain
  (it is proven by arithmetic and by the change being spendable).
- No signing, no broadcasting, no transaction building, no custom cryptography.
- No mainnet, no public testnet, no real wallet, no real funds.
- No packaging, no installer, no Windows or macOS build, no mobile bridge.

## Open decisions for the user

1. Whether the next XMR milestone should target a chain with hidden amounts, so
   change is proven the way it exists on mainnet. (The ZEC engine route is no
   longer open: it runs as a separate process, verified against the real binary,
   and the librustzcash adapter stays listed only so the alternative is visible.)
3. Licence: MIT, copyright Amr Hamdy, as `LICENSE` now records. The owner can
   replace it; nothing else in the repository depends on the choice.
