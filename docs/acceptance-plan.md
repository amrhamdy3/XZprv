# Recovery acceptance plan

## The acceptance rule

A restore passes when the recovered wallet matches the fixture on all of:

1. primary address and the full address set;
2. balance total, and the spendable/pending split;
3. every history row: txid, direction, amount, confirmations, height, change flag;
4. change outputs from earlier spends: present, and the same rows;
5. balance-from-history reconciliation, when the fixture declares the rule;
6. repeatability: recovering the same wallet twice gives the same snapshot.

A restore that produces the right address with the wrong history is a failure,
not a partial pass.

## Stage 0: synthetic, offline (this milestone)

- Two synthetic fixtures, XMR and ZEC, with `SYNTH-` placeholder addresses that
  are not valid mainnet addresses.
- A mock engine replays them; the harness proves it can tell a correct snapshot
  from a damaged one. The test suite damages one thing at a time (dropped change
  row, wrong address, off-by-one balance, truncated history, mock data claiming
  to be real) and asserts the harness fails on the right check.
- Evidence: `make test` and `make acceptance`.

Stage 0 proves the harness has teeth. It proves nothing about recovery.

## Stage 1: XMR against a real engine, still no funds

- Source a public, published test wallet: a stagenet seed and its expected
  address and balance, from Monero's own published test material or a public
  test vector, with the source URL and retrieval date recorded in the fixture's
  `provenance`. Publish the citation, not the seed.
- Run `monero-wallet-rpc` on Linux against a stagenet daemon, in a throwaway data
  directory, and implement the adapter's `recover` with exactly the calls listed
  in `xzprv/engines/xmr_rpc.py`: `restore_deterministic_wallet`, `get_address`,
  `get_balance`, `get_transfers`, `get_height`.
- Acceptance: the same six checks, on stagenet. A stagenet wallet holds no value,
  so this stays inside the "no real funds" rule.
- Expected work: the first real signal on the change-output question, because a
  restore that mishandles change will show it in checks 3, 4 and 5.

## Stage 2: ZEC engine decision, then the same acceptance

- Decide the ZEC route: bind librustzcash (Rust, MIT/Apache-2.0) through FFI, or
  run a separate engine process. The brief found no verified Python binding, so
  this is a decision, not a download.
- Then run the same six checks on Zcash testnet with a public test fixture.

## Stage 3: packaging and platform

- Linux packaging first, Windows next. Android and iOS last, and only after the
  engine bridges are tested rather than assumed.

## Rules that hold at every stage

- No mainnet and no real funds until the user explicitly approves a later stage.
- No signing or broadcasting in any acceptance run.
- No custom cryptography, ever.
- No secret material in the repository or in a fixture.
- Every claim about an upstream engine carries its exact source URL and the date
  it was read.
