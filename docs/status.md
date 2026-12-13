# Status, 13 Dec 2026 (milestone 3)

This file separates what was actually exercised from what is still only planned.
Nothing in this repository is production ready, and no wallet holds or moves
real funds.

## Verified in this milestone

| item | evidence |
| --- | --- |
| native XMR recovery after a real spend, including the change output | `python3 -m xzprv live-xmr`: the official `monero-wallet-rpc` 0.18.5.5 restores a wallet that mined and then spent on a throwaway local testnet chain; 16/16 harness checks pass, with balance total and split reproduced exactly from chain arithmetic |
| the expected values come from the chain, not the wallet | the run reads coinbase outputs, the spend transaction, its fee (inputs minus outputs, both visible on this young chain) and its change (outputs minus amount sent) through the daemon, then compares |
| the check can fail | the same run repeats the recovery with an expectation one piconero too high and the harness reports `fail` on `balance_total_matches` |
| every named check has a stated meaning | `xzprv checks`, plus `tests/test_checks.py`, which fails if a check ships without a description or a description outlives its check |
| one command line runs everything | `python3 -m xzprv {checks,acceptance,live-xmr,ui}`; `tests/test_cli.py` exercises the wiring |
| the console shows the real verdict and paints the chosen asset | screenshots at 880x754 for the initial state, an XMR run, a ZEC run and a local testnet run |
| the chain is isolated and leaves nothing behind | `--testnet --offline`, random loopback ports, no peers; the run deletes its data directory and the adapter deletes the wallet file it restored |

56 tests (52 run without a Monero install, 4 skip unless `XZPRV_MONERO_BIN` is
set), Python 3.10.12, Linux, no third-party packages in the harness.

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

- ZEC has no engine. No verified Python binding for librustzcash exists for this
  project; the choice (bind the Rust library, or run it as a separate process)
  is an open decision for the owner.
- RingCT-era change verification, subaddress enumeration, and any spend on a
  chain whose amounts are hidden.
- No signing, no broadcasting, no transaction building, no custom cryptography.
- No mainnet, no public testnet, no real wallet, no real funds.
- No packaging, no installer, no Windows or macOS build, no mobile bridge, no
  licence.

## Open decisions for the user

1. ZEC engine route: FFI bindings to librustzcash, or a separate engine process.
2. Whether the next XMR milestone should target a chain with hidden amounts, so
   change is proven the way it exists on mainnet.
3. Licence: still none, and still the owner's choice.
