# Evidence files

These JSON files are verbatim reports from local test runs, kept so the claims
in `docs/status.md` can be checked instead of trusted.

Two things a reader should know before reading them:

- **The addresses in these files are throwaway.** They come from wallets on a
  local chain whose data directories and wallet files were deleted at the end of
  the run. The keys that could spend to them no longer exist anywhere. They are
  formatted like mainnet addresses because a fakechain uses the mainnet address
  configuration, but **never send funds to any address in this directory**: they
  are unspendable by design and the money would be lost.
- **They contain no secrets.** No seed, no spend key, no view key, no wallet
  password, no token. What they carry is public chain material from a test
  chain: transaction ids, block heights, amounts, addresses, fees and timings.
  `tests/test_no_network_or_secrets.py` and the history scan described in
  `docs/threat-model.md` are what keep that true.

Every run also deletes its throwaway data directory, so a report is a record of
a run that no longer exists on disk.
