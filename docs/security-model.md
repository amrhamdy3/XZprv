# Security model, 13 Dec 2026

This file states, plainly, what this build can and cannot do. If a claim here
disagrees with the code, the code is wrong.

## What this build is

A test prototype for a self-custody wallet project. It exists to answer one
question honestly: **does a wallet restore return what the chain actually says
it should?** Everything else, including the graphical console, is scaffolding
around that question.

It is not a wallet. It cannot hold funds, and it has no way to send anything
anywhere real.

The project's scope is Monero. An experimental Zcash path (zingo-cli behind a
process boundary) remains in the code from earlier work; it is not part of the
project's scope any more, and this file keeps describing it because the code is
still in the tree.

## Boundaries this build keeps

| boundary | how it is kept |
| --- | --- |
| no keys in this repository | the engine holds keys; the Python layer never derives, encodes or stores them |
| no signing, no broadcasting | the adapter has no sign or send call, and its capability map says so; tests assert it |
| no mainnet, no public network | the live check starts `monerod` with `--testnet --offline` on random loopback ports, with no peers |
| no real funds | the live chain is mined from nothing on this machine; the wallet files are throwaway and deleted |
| no secret in a fixture | the fixture loader rejects inline seeds, private keys, passwords and unknown keys; a fixture may only reference a seed as `env:NAME` |
| no seed in a log or a report | the adapter reads the seed from the environment, never prints it, and deletes the wallet file it restored |
| no wallet state left behind | the live run deletes its whole data directory, and a test asserts the directory is gone and the seed variable is unset |
| loopback only | the wallet RPC client refuses any non-loopback host, because that RPC holds spending authority |
| the donation panel cannot pay anything | it shows the Monero project's public General Fund address and can save its QR code as a file; there is no send, sign or broadcast call behind it, and the address is a public donation address rather than a key |

The one spend this build performs is a transaction on the throwaway local
chain, submitted to its own peerless daemon. It exists so that a real change
output exists to verify. It cannot reach a public network: the daemon has no
peers and the wallet RPC only knows that daemon.

## What is proven today

- Native XMR recovery, against the official Monero engine (v0.18.5.5), on a
  throwaway local testnet chain: address, balance, balance split, and every
  history row, including the outgoing row of a real spend. The expected values
  are computed from chain facts (coinbase outputs, the spend transaction, its
  fee and its change), not from the wallet under test.
- The same run's negative control: an expectation one piconero too high fails,
  so a green result is not a rubber stamp.
- The harness's own failure modes: dropped change rows, wrong address, wrong
  balance, truncated history, mock data pretending to be real.

## What is not proven

- **Change outputs as history rows.** The Monero wallet RPC reports a spend as
  one outgoing row and does not surface the change output as its own row. On
  this build the change is therefore verified through the balance, which the
  chain arithmetic reproduces exactly. The synthetic fixture still covers the
  row-level change path.
- **RingCT-era behaviour.** A young local chain sits on an early hard fork, so
  its transactions carry visible amounts. That is what makes the change
  directly readable from the chain here. RingCT change has since been verified on
  the local `--regtest` chain, where the amounts are hidden and the change is
  proven by spending it after a restore; a mature public chain is still untested.
- **The experimental Zcash path, out of scope.** The engine runs as a separate
  process (zingo-cli, from zingolib v8.0.0) behind the same boundary as the XMR
  adapter. What is proven is offline address derivation from public test vectors
  (the recorded run used `--chain mainnet`), with a wrong-address
  control that fails. Not proven: funds, chain sync, a recovered balance or a
  recovered history with activity, or production recovery. Because zingo-cli
  takes the seed on its command line, where another local process can read it,
  the adapter accepts test vectors only: the seed variable must have `TEST` in
  its name or the run is refused.
- **Subaddresses.** The adapter enumerates the wallet's addresses and compares
  the balance behind each one, not just the primary; what it still does not
  compare is anything the engine does not report, and a created-but-unused
  subaddress does not survive a seed restore.
- **Everything production.** No installer, no Windows or macOS build, no mobile
  bridge, no published release. There is a packaging path (`pyproject.toml`
  builds a wheel, `RELEASING.md` describes it) and the licence is MIT, copyright
  Amr Hamdy; neither is a support promise.

## Threat notes

- The wallet RPC is a local process with spending authority. This build binds
  it to loopback, disables RPC login only for throwaway test wallets, and never
  exposes it.
- A fixture is untrusted input. It is validated on load, and it may only
  reference a seed, never contain one.
- The live check is slow and heavy by design: it mines, spends and rescans. It
  is opt-in (`--spend` is on by default in the CLI, `--no-spend` turns it off)
  and it never runs as part of the unit suite unless `XZPRV_MONERO_BIN` is set.
