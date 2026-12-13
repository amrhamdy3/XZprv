# Status, 13 Dec 2026 (milestone 2)

This file separates what was actually exercised from what is still only planned.
Nothing in this repository is production ready, and no wallet holds or moves
real funds.

## Verified in this milestone

| item | evidence |
| --- | --- |
| native XMR recovery works against a real Monero engine on Linux | `make live-xmr` (or `tests/test_xmr_live.py`): the official `monero-wallet-rpc` 0.18.5.5 restores a wallet from a seed and returns the address, balance, split and every history row the chain shows. 16/16 harness checks pass on a 81-block throwaway chain |
| the live check can actually fail | the same run repeats the recovery with an expectation one piconero too high; the harness reports `fail` on `balance_total_matches`, so a green result is not a rubber stamp |
| the chain, not the wallet, supplies the expected values | `xzprv/live/xmr_testnet.py` reads coinbase outputs from the daemon's blocks and derives the spendable split from the 60-block lock rule |
| the chain is isolated | the daemon runs `--testnet --offline` with a random loopback port and no peers; no mainnet, no public network, no funds, no signing, no broadcast |
| no wallet state survives the run | the throwaway data directory is deleted, and the adapter deletes the restored wallet file it created; the test asserts the directory is gone and the seed variable is unset |
| the test-only UI runs and shows the real verdict | `python3 -m xzprv.ui`; screenshots at 880x754 for the initial state, an XMR run, a ZEC run and a local testnet run |
| the synthetic harness still passes for XMR and ZEC | `make test`, `make acceptance` |
| adapters still refuse to sign or broadcast | `tests/test_native_adapters.py` |

48 tests (44 run without a Monero install, 4 skip unless `XZPRV_MONERO_BIN` is set), Python 3.10.12, Linux, no third-party packages in the harness.

## What the screenshots show, and what they do not

The window is a test console: no seed, key or password field, no send or sign
control, and every number is labelled a test value. In the headless
auto-capture run the radio indicator is not painted, so the screenshots show no
asset dot even though the run below it names the asset and its results. That is
a cosmetic defect of the capture driver, not of the checks.

## Not done, and not claimed

- ZEC has no engine. No verified Python binding for librustzcash exists for this
  project, so ZEC recovery is still exercised only by the mock engine. The next
  step is a decision: bind the Rust library, or run it as a separate engine
  process and talk to it over a local socket.
- Change outputs are not yet proven on live data: the local chain was mined to
  but never spent from, so every live row is a coinbase input. The change path
  is covered only by the synthetic fixture.
- Subaddresses are not enumerated by the adapter; only the primary address is
  compared.
- No signing, no broadcasting, no transaction building, no custom cryptography.
- No mainnet, no public testnet, no real wallet, no real funds.
- No packaging, no installer, no Windows or macOS build, no mobile bridge.

## Open decisions for the user

1. ZEC engine route: FFI bindings to librustzcash, or a separate engine process.
2. Whether the next XMR milestone spends from the throwaway chain, so change
   outputs are proven on live data too.
3. Licence: still none, and still the owner's choice.
