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

## Stage 1: XMR against a real engine, still no funds (done, by a different route)

What this stage planned was a public stagenet wallet and a stagenet daemon. What
was built is an **isolated local chain instead**, deliberately: the project's own
scope forbids any public network, and a stagenet daemon would put this build on
one. The plan is corrected here rather than left to disagree with the code.

What actually runs (`xzprv/live/xmr_testnet.py`, `python3 -m xzprv live-xmr`):

- start the official `monerod` with `--testnet --offline` on random loopback
  ports, so it has no peers and reaches no network;
- mine a throwaway wallet to a real balance through the daemon console, then
  **spend** from it to a second throwaway wallet on the same chain, so a real
  change output exists;
- read the coinbase outputs and the spend transaction from the chain, including
  its fee and its change, and build the fixture's expectations from those chain
  facts rather than from the wallet under test;
- restore the wallet from its seed with the official `monero-wallet-rpc` and run
  the same acceptance checks;
- repeat the recovery with an expectation one piconero too high, to prove the
  checks can fail on live data.

What this route cannot show: a chain whose amounts are hidden by RingCT. A young
testnet chain sits on an early hard fork, so its transactions carry visible
amounts, which is exactly what makes the change readable from the chain. That gap
is now covered separately by `xzprv/live/xmr_ringct.py` (`python3 -m xzprv
live-ringct`): a local `--regtest` chain starts at hard-fork version 16, so its
spends are RingCT, and there the change is proven by being spendable after a
restore rather than by reading an amount the chain hides. What remains unproven
there is stated in `docs/status.md`: ring decoys from a tiny chain, and the
change's value, which is arithmetic over public numbers rather than a chain read.

A stagenet run with a published test wallet remains a valid later stage, once
the scope allows a public network; it would need the fixture's `provenance` to
carry the citation and retrieval date.

## Stage 2: ZEC engine decision (retired: Zcash is out of scope)

Zcash is no longer part of the project's scope. This stage is kept as a record of
the decision that was made before it was dropped; nothing below is a plan.

- The ZEC route is decided: run the engine as a separate process (zingo-cli),
  not FFI into librustzcash. The address check is verified against the real
  binary; balances and history are not, because they need an indexer. The
  original note read: the brief found no verified Python binding, so
  this is a decision, not a download.
- Then run the same six checks on Zcash testnet with a public test fixture. (Not
  pursued: out of scope.)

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
