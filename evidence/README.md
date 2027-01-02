# Evidence files

These JSON files are verbatim reports from local test runs, kept so the claims
in `docs/status.md` can be checked instead of trusted.

Two things a reader should know before reading them:

- **The addresses in these files are throwaway.** They come from wallets on a
  local chain whose data directories and wallet files were deleted at the end of
  the run. The keys that could spend to them no longer exist anywhere. Each one
  is formatted for the network its own run used: the stagenet runs
  (`restore-matrix`, `stagenet-send`, `seed-export-restore`,
  `wrong-offset-demo`) produce stagenet addresses, which start with 5, and the
  regtest/fakechain runs (`ringct-hidden-spend`, `subaddress-recovery`,
  `two-wallet-legacy`) use the mainnet address configuration, which starts with
  4, or 8 for a subaddress. Whichever network an address names, **never send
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

Two claim runs sit here rather than one. `restore-claim-live.json` is a chain whose
amounts are in the clear; `restore-claim-hidden.json` is a regtest chain with RingCT
active, where a second wallet pays the first and the claim records two receipts
whose amounts only the wallet can decrypt.

Every run also deletes its throwaway data directory, so a report is a record of
a run that no longer exists on disk.
