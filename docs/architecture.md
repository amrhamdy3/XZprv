# Architecture: the Python application layer and the engine boundary

## The split

The architecture brief (private, 13 Dec 2026) settles one split that this
scaffold follows:

- **Python owns the application**: configuration, node lists, language, UI logic,
  and the recovery acceptance harness.
- **A native wallet engine owns the wallet**: key storage, address derivation,
  chain scanning, shielding, transaction construction and signing.

No maintained pure-Python signing engine suitable for this project was found, and
bridging a native library is a different thing from rewriting signing in Python.
So this repository contains no cryptography of its own on the wallet path: it signs no transaction and derives no key. (The sealed backup and the attestation do hold cryptography - X25519, ML-KEM, HKDF-SHA256, AES-256-GCM and Ed25519 - and those are described where they live, in `docs/backup-format.md` and `docs/restore-attestation.md`.) If a future adapter needs a
native library, it wraps that library through a process boundary or FFI; it does
not reimplement key derivation, address encoding or signing.

## Layers

```
  UI / app logic (Python)          config, language, node list, screens
        |
  WalletEngine  (xzprv/engines)    one adapter per asset, MOCK or NATIVE
        |
  native engine                    monero-wallet-rpc (XMR, desktop)
        |
  node / chain                     local daemon, or a remote node the user picks
```

`WalletEngine` has three required methods: `capabilities()`, `available()` and
`recover(fixture)`, and the Monero adapter adds one named method per wallet
operation: open, create, stop, address, network, height, refresh, balance,
incoming, outgoing, transfer, transfer status, seed export, change password,
restore, close. An adapter that cannot serve a request raises
`EngineUnavailable`. It never returns placeholder data, because placeholder data
in a recovery path is how a broken restore looks successful.

## Engines today

| engine | asset | kind | state |
| --- | --- | --- | --- |
| `mock://xmr` | XMR | MOCK | available, replays the synthetic fixture only |
| `monero-wallet-rpc` | XMR | NATIVE | restore, scan, read balances and history, clean up; refuses non-loopback hosts |

Version pin from the brief, to re-verify before implementation: Monero v0.18.5.5
(official wallet RPC, BSD-3).

## The signature-scheme seam

`xzprv/crypto` is where a signing scheme plugs in. It holds no cryptography: the
interface (`SignatureScheme`), the registry, and the refusal. That placement is
the point of the split above - this layer never signs, so what it can own is the
statement of which scheme a network actually verifies.

| scheme | status | accepted by |
| --- | --- | --- |
| Ed25519 | `accepted-by-network` | Monero mainnet |
| ML-DSA-65 (FIPS 204) | `research-only` | nothing |
| SPHINCS+ | `research-only` | nothing |

`require("ml-dsa-65", Asset.XMR)` raises `SchemeUnavailable` with the reason and
the source, so no caller can describe a spend the chain would reject and call it
a feature. `python3 -m xzprv scheme` prints the same four lines, and
`tests/test_crypto_seam.py` holds every research entry to an empty network list
and the console to naming no scheme at all. The package addresses nothing but
loopback, so the source is carried without its scheme prefix, as
`xzprv/support.py` does.

A post-quantum signature is not a wallet feature waiting on a flag. It needs
consensus rules that verify it, an address format that carries the new keys, and
a migration path for wallets that already hold coins - and the third one is not
something a wallet can do alone. All of it is research in
monero-project/research-lab issue 167, which has no dates. The seam is where the
wallet half of that change would land, and it is the only place in the package
that names a scheme.

## Storage

- Non-secret app preferences (language, chosen node, display options) may live in
  a plain Python-managed config file.
- Secret material (seed, keys, wallet files) belongs to the engine, in its own
  data directory, and never enters the Python config or this repository.
- Fixtures carry references (`seed_ref`, `wallet_file_ref`), never values.

## Privacy, stated carefully

A local wallet RPC and a remote node are two separate controls:

- the node does not receive the wallet's keys or the wallet file;
- the node does see the user's IP and the transactions the user broadcasts;
- depending on wallet settings and the protocol, a node the user marks trusted
  may also see which outputs belong to the wallet.

So "local engine" does not by itself mean "private network path". The two
choices are configured separately and are described separately in the UI.

## Packaging

Linux first (this milestone runs there), Windows after. Mobile is in the plan but
the engine bridges and app packaging for Android and iOS are candidates that need
testing, not proven support. The engine is reached through a process boundary
rather than a library bound into Python, because a child process can be shipped
and sandboxed where a bound library cannot be swapped without rebuilding
everything.
