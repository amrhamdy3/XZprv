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
So this repository contains no cryptography at all. If a future adapter needs a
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

`WalletEngine` has three methods: `capabilities()`, `available()` and
`recover(fixture)`. An adapter that cannot serve a request raises
`EngineUnavailable`. It never returns placeholder data, because placeholder data
in a recovery path is how a broken restore looks successful.

## Engines today

| engine | asset | kind | state |
| --- | --- | --- | --- |
| `mock://xmr`, `mock://zec` | both | MOCK | available, replays synthetic fixtures only |
| `monero-wallet-rpc` | XMR | NATIVE | restore, scan, read balances and history, clean up; refuses non-loopback hosts |
| `zingo-cli` (process) | ZEC | NATIVE | experimental, out of scope: runs the ZEC engine as a child process; offline address derivation, verified against the real binary |
| `librustzcash` (stub) | ZEC | NATIVE | experimental, out of scope: reports unavailable with a reason, never fakes data; listed so the alternative stays visible |
| `librustzcash` | ZEC | NATIVE | experimental, out of scope: unavailable, no verified Python binding and no Python ZEC engine was found |

Zcash is not part of the project's scope. The ZEC adapters stay in the tree as an
experimental path from earlier work; the asset a build is expected to support is
Monero.

Version pin from the brief, to re-verify before implementation: Monero v0.18.5.5
(official wallet RPC, BSD-3). The brief's Zcash pins (`zcash_client_backend`
0.25.0, `zcash_client_sqlite` 0.23.0, Zallet v0.1.0-beta.4, Zaino) are kept only
as a record: Zcash is out of scope and none of them is a plan.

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
testing, not proven support. The engine choice for the experimental Zcash path was
settled in favour of a separate engine process, because it decides what a mobile
build would even wrap:
a child process can be shipped and sandboxed, a Rust library bound into Python
cannot be swapped without rebuilding everything. That path is out of scope now,
so the choice is a record rather than a plan.
