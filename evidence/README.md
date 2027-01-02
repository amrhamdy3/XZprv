# Evidence files

These JSON files are verbatim reports from local test runs, kept so the claims
in `docs/status.md` can be checked instead of trusted.

Two things a reader should know before reading them:

- **The addresses in these files are throwaway.** They come from wallets on a
  local chain whose data directories and wallet files were deleted at the end of
  the run. The keys that could spend to them no longer exist anywhere. Each one
  is formatted for the network its own run used: the stagenet runs
  (`restore-matrix`, `stagenet-send`, `seed-export-restore`,
  `wrong-offset-demo`) produce stagenet addresses, which start with 5, the
  regtest/fakechain runs (`ringct-hidden-spend`, `subaddress-recovery`,
  `two-wallet-legacy`) use the mainnet address configuration, which starts with
  4, or 8 for a subaddress, and `restore-claim-live` is a testnet run, whose
  address starts with 9. Whichever network an address names, **never send
  funds to any address in this directory**: they are unspendable by design and
  the money would be lost.
- **They contain no secrets.** No seed, no spend key, no view key, no wallet
  password, no token. What they carry is public chain material from a test
  chain: transaction ids, block heights, amounts, addresses, fees and timings.
  `tests/test_no_network_or_secrets.py` reads every file in this directory and
  fails on a value under a secret-shaped key that is not a fingerprint, a count,
  a flag or a public address, and on any value or line that is a polyseed
  phrase; the history scan described in `docs/threat-model.md` is the second
  guard.

- **`polyseed-cell-master-<xzprv sha7>-<monero sha7>.json` is a CI run, not a
  local one.** Its name carries both commits, because a build of monero master is
  a moving target. It is written by `.github/workflows/polyseed-master.yml` in
  the shape `xzprv/live/polyseed_evidence.py` builds: checks counted by side,
  controls that had to be observed failing, and `not_proven` / `cannot_be_trusted`
  inside the file. The phrase it restores is monero's own pinned functional-test
  phrase, named by id and sha256 rather than written, for the same reason no
  seed appears here.
- **`two-wallet-legacy.json` is a historical capture, not reproducible evidence.**
  It was made on 21 Dec 2026 by `scripts/two_wallet_check.py`, which derived the
  same wallet with monero-python and with monero-wallet-rpc. The 25-word seed it
  ran on is recorded only as a fingerprint, so nobody can re-derive those two
  addresses from this file, and the script imports `pycryptonight` at module
  level, which is in no requirements file. The seed is deliberately not added:
  a repository that publishes a seed in its evidence folder teaches the wrong
  habit whatever the funds were worth. What does still check out from it is
  narrow - monero-python 1.1.1 and monero-wallet-rpc 0.18.5.5 derive the same
  plain address from a seed, and the documented offset string hashes to the
  `offset_fingerprint` in the file - and nothing here is cited as an independent
  check of this build. The second decoder that is ours is the matrix harness in
  `docs/restore-matrix.md`, described there as ours.

- **`as_expected` is a subset test, not equality.** In the claim runs it means
  every failure named in `expected_failures` did fail; it does not mean nothing
  else failed. `receipt_at_the_wrong_height` fails on `outputs_recovered` and
  `receipts_are_anchored` while `expected_failures` names only the second, and
  `as_expected` is still true. That is what "fails at the check named for it"
  means in this project: the named check fails, not that it is the only one.

Two claim runs sit here rather than one. `restore-claim-live.json` is a chain whose
amounts are in the clear; `restore-claim-hidden.json` is a regtest chain with RingCT
active, where a second wallet pays the first and the claim records two receipts
whose amounts only the wallet can decrypt.

Every run also deletes its throwaway data directory, so a report is a record of
a run that no longer exists on disk.
