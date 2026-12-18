# Status, 15 Dec 2026 (milestone 4)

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
| quantum readiness, honestly stated | `docs/quantum-readiness.md` says what Shor and Grover break, why a privacy coin carries harvest-now-decrypt-later exposure beyond theft, that XMR is not post-quantum today, and what this build can and cannot do about it. The hybrid prototype itself lives in a separate public repository, <https://github.com/amrhamdy3/xzprv-pq>, and is not part of this one |
| CI on every push | `.github/workflows/ci.yml` runs on every push and pull request across Python 3.10 and 3.12: the check catalogue, the offline suite, `make security`, and `python3 -m xzprv acceptance`. The live XMR checks need the official Monero binaries and print a skip when `XZPRV_MONERO_BIN` is unset, which is how they run in CI; the Actions tab of the repository; `.github/workflows/ci.yml` |
| current tagged release | **v0.3.1 is the tagged release**, 16 Dec 2026: <https://github.com/amrhamdy3/XZprv/releases/tag/v0.3.1>. All seven payloads are attached: four desktop archives, a Python wheel, a source archive and `SHA256SUMS.txt`, whose six payload hashes all verify. Its body records what changed. History: v0.2.5 (15 Dec 2026) shipped the same six payloads at 185 discovered tests |
| prebuilt binaries for four OSes | the `release` workflow builds a one-file binary with PyInstaller for Linux x86_64 (ubuntu-22.04), Windows x64 (windows-2022), macOS arm64 (macos-15) and macOS x86_64 (macos-15-intel), stamps the version with the short commit before building, and then **runs each binary on its own machine**, grepping its output for `build commit <sha>`, `summary: mock 1 pass / 0 fail`, an `unavailable` engine line and `19 named checks`. A green job therefore means the binary executed there, not that it compiled. The publish job collects the wheel, the sdist and the four binaries, writes `SHA256SUMS.txt` over all of them and attaches them. For v0.3.1 the release workflow run is https://github.com/amrhamdy3/XZprv/actions/runs/49885211409 and the CI run on the same tag is https://github.com/amrhamdy3/XZprv/actions/runs/49885211144, both green; the release is https://github.com/amrhamdy3/XZprv/releases/tag/v0.3.1. The Linux binary from that release, downloaded and run here, printed `xzprv 0.3.1+8c425fd`. The binaries are unsigned, so macOS Gatekeeper and Windows SmartScreen may warn on first run |
| disclosure warnings in the console | the console prints the disclosure section under every run: a fresh receipt, a reused address, an address export with history behind it, and the standing view-key warning. The logic is `xzprv.exposure.console_lines`, pure and tested without GTK, and the console calls it; `python3 -m unittest tests.test_exposure`; `tests/test_exposure.py` |
| the restore matrix: four kinds of seed, each restored and then checked against the chain | `python3 -m xzprv restore-matrix`: on a throwaway local stagenet chain, a legacy 25-word seed, a seed with an offset, a wallet password and a polyseed phrase each get what the matrix says they get. 14 named checks, four cells proven, 48 seconds; the expected values are the coinbase outputs and the payment transaction the daemon reports, not anything the wallet says about itself. `evidence/restore-matrix.json`; `docs/restore-matrix.md` |
| a missing or wrong seed offset fails loudly instead of returning an empty wallet | the same seed with no offset and with its offset derive two different addresses, and the run compares addresses first: the failure names both wallets and says the restored one will never receive the payment. A wrong wallet password is refused by the engine when the file is opened, and a second file password on the same seed derives the same address, so the password is file encryption and not seed material. Four checks in the offset and password cells of `evidence/restore-matrix.json` |
| the polyseed format is read, and its limits are stated | `xzprv/seedformats.py` decodes a polyseed to its birthday, feature bits and a one-way secret fingerprint, and derives no key. It reproduces the reference implementation's own vectors (`tests/data/restore-matrix-vectors.json`, from `tevador/polyseed` `tests/tests.c`), and it shows that a wrong passphrase produces a phrase that still validates with a different secret, which is why only a chain comparison can catch it. The pinned engine v0.18.5.5 refuses a 16-word phrase with `Electrum-style word list failed verification`, recorded as a proven refusal; the polyseed restore itself is unproven because no release carries the format |
| the command a stranger runs first | `python3 -m xzprv acceptance` exits 0 on a clean checkout. The shipped fixtures reference their test seeds through the environment (`env:XZPRV_XMR_TEST_SEED`) instead of carrying one inline, so nothing fails on a missing variable: the native engines report themselves unavailable and the mock engines pass. A synthetic fixture is never paired with a native engine, because placeholder addresses are not evidence for one, and that is reported as unavailable rather than silently skipped. Tests in `tests/test_shipped_fixtures.py` hold the shipped set to the rule the adapters enforce; `python3 -m xzprv acceptance`; the summary line of that command |
| every named check has a stated meaning | `xzprv checks`, plus `tests/test_checks.py`, which fails if a check ships without a description or a description outlives its check |
| the signature-scheme seam is code, not a sentence | `xzprv/crypto` holds the interface, the registry and the refusal, and no cryptography: Monero mainnet accepts Ed25519, and a post-quantum scheme is refused with its status and its source rather than attempted. `python3 -m xzprv scheme` prints the four lines; `tests/test_crypto_seam.py` holds every research entry to an empty network list, refuses `ml-dsa-65` and `sphincs+` on XMR, and keeps the console naming no scheme. The source for the post-quantum status is monero-project/research-lab issue 167, which has no dates |
| one command line runs everything | `python3 -m xzprv {checks,acceptance,live-xmr,live-ringct,live-subaddress,exposure,support,scheme,ui}`; `tests/test_cli.py` and `tests/test_support.py` exercise the wiring |
| the donation panel shows a verified address and cannot spend it | `python3 -m xzprv support` prints the Monero project's General Fund address, a QR code for it and the two pages it came from. The address is one constant in `xzprv/support.py` with the date it was read, `tests/test_support.py` holds it to that exact string, and the same file records where it came from and when. The panel exposes no send, sign or broadcast name, and a test holds it to that; the wallet's own send path is separate and is not behind the panel. The QR encoder is `xzprv/qr.py`, standard library only; its matrix was compared module for module against two independent encoders and the rendered PNG was decoded back to the address |
| the console shows the real verdict | screenshots at 900x800 for the initial state and an XMR run, captured from the X server by `scripts/capture_ui.sh` |
| the console can start the live check itself | the button runs the same `xzprv.live.xmr_testnet.run` the CLI uses, in a worker thread, and the window paints the result when the run finishes. `XZPRV_MONERO_BIN=... scripts/capture_ui.sh DIR --live` captured all three states on a 1 GB machine: the initial screen, the synthetic XMR check, and the local testnet run, the last showing the chain facts, the expected spendable line taken from the run's own report and every named check ok. Until v0.3.1 the window stalled before painting that third state, which is why this row used to say the native evidence was the CLI run and not a screenshot |
| the wallet build matters for a local hidden-amount chain | the wallet in Monero **v0.18.5.5 cannot scan a regtest chain**: it answers every refresh with `Unexpected hard fork version v16 at height 1` (upstream monero-project/monero#8600). The run above pins the **v0.18.1.0** wallet and daemon, whose tarball SHA256 `9318e522a5cf95bc856772f15d7507fdef2c028e01f70d020078ad5e208f1304` matches the hash on the official release page. That pin is a testing detail, not a recommendation |
| the chain is isolated and leaves nothing behind | `--testnet --offline`, random loopback ports, no peers; the run deletes its data directory and the adapter deletes the wallet file it restored |

227 tests (164 run without the Monero binaries, the backup extra or a display:
63 skip, of which 56 need the `backup` extra, 2 need GTK and a display, and 5
need `XZPRV_MONERO_BIN` set), Python 3.10.12, Linux, no third-party packages in
the harness itself.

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

- Paying the donation address from this build. The Support Monero panel is
  display only. Sending from inside the wallet exists: `xzprv send`, stagenet by
  default, tested end to end on stagenet.
- Subaddress scaling: the adapter asks the wallet for the balance behind each
  address the account-wide balance list omits, which is one extra call per quiet
  address. A wallet with hundreds of subaddresses is untested.
- Ring signatures against a mature chain: the hidden-amount run builds rings
  from decoys on its own tiny chain, so decoy selection on mainnet is not
  exercised, and the change's *value* is still never read off a RingCT chain
  (it is proven by arithmetic and by the change being spendable).
- No custom cryptography, and no transaction building outside the engine;
  signing and broadcasting go through it.
- No mainnet sending has been tested; no public testnet; the wallets the live
  checks make are throwaway and deleted.
- No installer or mobile bridge in this desktop release.

## Not done in the restore matrix, and not claimed

- Restoring a polyseed. The format is in Monero master and in no release, so
  the matrix records the pinned engine's refusal as proven and the restore
  itself as unproven. Nothing in this build can check a polyseed against a chain.
- The same seed in a different wallet. The matrix compares one engine against
  the chain, not two wallets against each other, which is the comparison the
  Cake passphrase defect would need.
- Mainnet, and any chain mature enough to hide amounts.

## Open decisions for the user

1. Whether the next XMR milestone should target a chain with hidden amounts, so
   change is proven the way it exists on mainnet.
2. Licence: MIT, copyright Amr Hamdy, as `LICENSE` now records. The owner can
   replace it; nothing else in the repository depends on the choice.
