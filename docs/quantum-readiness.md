# Quantum readiness

What a quantum computer would break, why a privacy coin has a second problem
beyond theft, and what this build can and cannot do about either. It is the
public half of the note; the prototype itself lives in a separate private
repository while it is unfinished.

## What breaks

- **Shor's algorithm** breaks the public-key cryptography wallets run on:
  elliptic-curve key exchange and elliptic-curve signatures. A machine with
  enough stable qubits could recover a private key from a public key.
- **Grover's algorithm** halves the effective strength of symmetric primitives.
  A 256-bit hash or cipher keeps roughly 128 bits against it, which is why
  SHA-256 and AES-256 are not the emergency; signatures and key exchange are.

## Why a privacy coin has a second problem

For a transparent chain the exposure is theft. For a privacy chain there is a
second, quieter exposure: transactions already on chain carry amounts and
addresses encrypted to keys derived from the recipient's keys. An adversary
recording the chain today and able to derive those keys later learns the
amounts, the addresses and the graph of payments of everything already
recorded. That is harvest now, decrypt later: the loss is retroactive privacy,
and it happens even if every coin is spent safely first.

## Where Monero and Zcash are

Neither network has post-quantum signatures or post-quantum key exchange
activated today. Both publish their work through their own processes, and
anyone building on them should read those sources directly rather than a
vendor summary:

- Monero: <https://www.getmonero.org> and <https://github.com/monero-project/monero>
- Zcash: <https://zips.z.cash>, <https://github.com/zcash/zips>, <https://github.com/zcash/zcash>

Privacy upgrades in flight on both projects are privacy work, not post-quantum
work. Treating them as post-quantum would be a category error.

## What this repository does about it

Two things, both tested:

1. **A fresh subaddress per receipt instead of address reuse**, proven on a
   local RingCT chain: a second wallet pays into a derived address, the wallet is
   restored from its seed, and the recovered wallet must derive the same
   subaddress set with the same balance behind each address. Reuse is what makes
   one key compromise retroactively link everything.
2. **Disclosure warnings before an operation** (`python3 -m xzprv exposure`):
   address reuse, exporting an address that already has history, and sharing a
   view key, which always warns because a view key reads every payment it covers,
   including ones made after it was shared.

## What it does not do

- It does not make XMR or ZEC post-quantum. Neither chain accepts post-quantum
  signatures today and no address format in either carries them.
- It does not mitigate the harvest-now-decrypt-later exposure of chain data that
  is already recorded.
- Key migration to a hybrid scheme is described as a chain-level change, not
  implemented here, because a wallet cannot do it alone.
- The hybrid post-quantum prototype (X25519 with ML-KEM, Ed25519 with ML-DSA,
  with its benchmark) is in a separate private repository while it is unfinished.
  Nothing in this repository imports it and no claim here rests on it.
