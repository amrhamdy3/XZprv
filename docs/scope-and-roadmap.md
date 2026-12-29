# Scope and roadmap

A decision record, initially written 16 Dec 2026 and updated 29 Dec 2026. It
records what this project is today, which parts of a bigger plan already exist
here and where, what was considered and dropped, and the one fact that governs
the rest.

## What XZprv is today

A test project that checks one thing: does a restored Monero wallet return what
the chain says it should. It is a wallet on stagenet: it receives and it sends;
it holds no funds of its own, and it touches no chain by default beyond stagenet
and a throwaway local one; mainnet is reachable only behind
`--accept-mainnet-risk` and its warning, and sending on it is untested.

## What already exists, and where

- **A sealed backup.** The hybrid container (X25519 with ML-KEM-768) is
  implemented in this repository in `xzprv/backup/`, ported byte-compatibly from
  the reference in xzprv-pq on the branch `vault-ml-kem` (`docs/vault.md`,
  `xzprv_pq/vault.py`), and `docs/backup-format.md` describes the format as it
  ships here. The Android implementation of the same format is in this repository
  on the branch `android-vault`, tagged `android-v0.1.1`.
- **A named seam between the crypto layer and the UI.** `xzprv/crypto/__init__.py`
  is a registry of signing schemes: Ed25519 is the
  one it accepts, the post-quantum ones are registered and refused, and the
  console asks the registry instead of deciding for itself.
  `tests/test_crypto_seam.py` holds that seam.
- **An Android build.** Tag `android-v0.1.1`: XZprv Vault, which seals and opens
  files, asks for no network permission, and whose APK is unsigned on purpose
  because F-Droid signs what it builds. It has not been run on a phone or an
  emulator. F-Droid is held back by one rule rather than by the code: its
  inclusion policy asks for three months in public before listing, and this app
  has existed since 15 Dec 2026 (`docs/f-droid.md` on the `android-vault`
  branch).
- **A CCS proposal.** Submitted as [MR !719](https://repo.getmonero.org/monero-project/ccs-proposals/-/merge_requests/719)
  in `monero-project/ccs-proposals`; the live GitLab record is open as of 29 Dec
  2026. It requests 25 XMR over three milestones: polyseed restore coverage and
  reproducible builds (10 XMR), an F-Droid build with finished metadata
  (8 XMR), and a public security review with an integration guide (7 XMR).
  `docs/ccs-readiness.md` tracks its current status. The local file
  `ccs/amr-hamdy-xzprv-pq-wallet-hardening.md` is an earlier, separate draft,
  not the submitted proposal.

## Considered and rejected

- **A quantum random number generator as a security feature.** It does not
  remove a real threat, and it moves trust to an outside provider.
- **Rewriting the project in Flutter, or from scratch.** It would discard
  working, tested code to serve a purpose this project does not have.

## The fact that governs all of it

Monero mainnet authorises a spend with ring signatures (CLSAG) built on the
Ed25519 curve and rejects a transaction carrying a post-quantum signature, so no
wallet can claim post-quantum transaction signing today. This project claims
none.

## The line this record draws

Turning this into a full consumer wallet for every device would be a separate
project with its own scope, not a continuation of this one.
