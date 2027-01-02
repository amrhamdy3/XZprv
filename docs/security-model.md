# Security model, 16 Dec 2026

This file states, plainly, what this build can and cannot do. If a claim here
disagrees with the code, the code is wrong.

## What this build is

A test prototype for a self-custody wallet project. It exists to answer one
question honestly: **does a wallet restore return what the chain actually says
it should?** Everything else, including the graphical console, is scaffolding
around that question.

Monero is the whole of its scope. Every chain this build can reach is a Monero
network, and the seed formats it reads are Monero's: the legacy 25-word phrase
and the 16-word polyseed. Nothing here reads another coin's seed or talks to
another coin's chain.

It is a wallet: it receives, and it sends through the engine on stagenet, and
on mainnet only with an explicit opt-in. The engine does the signing inside its
own process; the Python layer never signs a transaction. (It does hold the
cryptography of the sealed backup and of the attestation, which are not
spending paths.) The chains this build talks to are a
throwaway local one and the public stagenet.

## Boundaries this build keeps

| boundary | how it is kept |
| --- | --- |
| no keys in this repository | the engine holds keys; the Python layer never derives, encodes or stores them |
| signing and broadcasting only through the engine | the adapter has named calls for each operation and no general surface; the engine builds, signs and relays in its own process, and the network gate runs before any of it |
| mainnet only with an opt-in | stagenet is the default; mainnet needs `--accept-mainnet-risk` and its warning, and sending on it is untested |
| no real funds | the live chain is mined from nothing on this machine; the wallet files are throwaway and deleted |
| no secret in a fixture | the fixture loader rejects inline seeds, private keys, passwords and unknown keys; a fixture may only reference a seed as `env:NAME` |
| no seed in a log or a report | the adapter reads the seed from the environment, never prints it, and deletes the wallet file it restored |
| the seed-format reader derives no key | `xzprv/seedformats.py` reads a phrase's format and the metadata it carries (a polyseed's birthday, feature bits and encryption flag) and reports a one-way fingerprint of the secret. It does not derive, encode or return a wallet key, and it computes no elliptic-curve operation: the only thing it does with a secret is hash it for comparison, and the mask it derives is a passphrase mask, checked against OpenSSL's PBKDF2 byte for byte |
| a deliberate defect lives only in the test tree | `tests/doubles/raw_bytes_derivation.py` reproduces cake_wallet#3722 on purpose, so the check that catches a non-normalised passphrase can be shown to catch it. Its first line says what it is, it is not in the `packages` list in `pyproject.toml`, and `tests/test_restore_matrix.py` holds that line |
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
  history row the wallet RPC exposes, including the outgoing row of a real
  spend. The expected values are computed from chain facts (coinbase outputs,
  the spend transaction, its fee and its change), not from the wallet under
  test.
- The same run's negative control: an expectation one piconero too high fails,
  so a green result is not a rubber stamp.
- The harness's own failure modes: dropped change rows, wrong address, wrong
  balance, truncated history, mock data pretending to be real.

## What is not proven

- **Change outputs as history rows.** The Monero wallet RPC reports a spend as
  one outgoing row and does not expose the change output as its own history row,
  so a restore cannot be checked row for row on change. Change is verified by
  balance arithmetic instead, which the chain facts reproduce exactly, and the
  row-level change path is covered only by a synthetic fixture, not by a real
  chain.
- **RingCT-era behaviour.** A young local chain sits on an early hard fork, so
  its transactions carry visible amounts. That is what makes the change
  directly readable from the chain here. RingCT change has since been verified on
  the local `--regtest` chain, where the amounts are hidden and the change is
  proven by spending it after a restore; a mature public chain is still untested.
- **Subaddresses.** The adapter enumerates the wallet's addresses and compares
  the balance behind each one, not just the primary; what it still does not
  compare is anything the engine does not report, and a created-but-unused
  subaddress does not survive a seed restore.
- **Production readiness.** Not claimed, and nothing here should be read as it.
  What exists is a tagged test release: v0.4.4, published 2 Jan 2027, which
  fixes what the 2 January audit found in the desktop build, the release gate,
  the sealed container's output write and its size bound, the CLI's refusals and
  fourteen documentation claims, and carries the restore claim, the attestation,
  the suite slot and the polyseed matrix cell, with four desktop archives
  (Linux x86_64, Windows x64, macOS arm64, macOS x86_64), a
  Python wheel, a source archive and `SHA256SUMS.txt` over all of them, built by
  the release workflow, with each desktop binary run on its own runner. The
  binaries are unsigned, and there is no installer, no mobile bridge and no
  support promise. The licence is MIT, copyright Amr Hamdy.
- **A polyseed restore in this build.** The seed-format reader decodes a
  polyseed and the matrix records what the pinned engine does with one (it
  refuses it). No released engine can restore a polyseed, so this build cannot
  check one against a chain. The one such check is a build of monero master on a
  private chain, recorded in `docs/restore-matrix.md`.
- **The hybrid backup format.** Sealed containers ship in this build: `python3 -m
  xzprv backup --help` lists keygen, pubkey, seal, describe and open. The key agreement
  is a suite slot rather than a fixed scheme: suite 1, X25519 with ML-KEM-768, is
  what the shipped container uses, at container version 1, and suite 2, X25519
  with HQC-128, is carried at version 2 to show that a second suite is a new
  identifier and a new version rather than a change to the claim, the check or the
  reader above it. Neither suite is a claim that a KEM has been chosen. A
  container opens only if both halves of its own suite are broken;
  `tests/test_backup.py` drives the case where the
  classical half is rewritten with an attacker-held key, and the container still
  does not open. That is not a verified guarantee: nobody outside has
  reviewed the format, and it seals files rather than making the wallet
  post-quantum. It needs the optional `backup` extra,
  `python3 -m pip install 'xzprv[backup]'`.

## Threat notes

- The wallet RPC is a local process with spending authority. This build binds
  it to loopback, disables RPC login only for throwaway test wallets, and never
  exposes it.
- A fixture is untrusted input. It is validated on load, and it may only
  reference a seed, never contain one.
- The live check is slow and heavy by design: it mines, spends and rescans. It
  is opt-in (`--spend` is on by default in the CLI, `--no-spend` turns it off)
  and it never runs as part of the unit suite unless `XZPRV_MONERO_BIN` is set.
