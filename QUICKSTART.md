# Quickstart: verify XZprv yourself

Ten minutes on a clean Linux box, no wallet, no funds, no keys. You will install
the package in a throwaway environment and run the checks the project claims.

XZprv is a test-only prototype: no signing, no broadcasting, no mainnet. Nothing
below touches real money.

You need: Linux, Python 3.10 or newer (`python3 --version`), `git`, and network
access the first time, so `pip` can fetch the build backend.

## Or: a prebuilt archive, no Python at all

Every release from v0.2.3 attaches one archive per platform: Linux x86_64,
Windows x64, macOS arm64 and macOS x86_64. Download the one for your machine and
unpack it:

```sh
tar xzf xzprv-linux-x86_64.tar.gz     # .zip on Windows
cd xzprv-linux-x86_64
./xzprv
```

In [v0.2.5](https://github.com/amrhamdy3/XZprv/releases/tag/v0.2.5), the Windows x64, Linux x86_64 and macOS arm64 archives
include `zingo-cli` and `nym-proxy`. The Intel macOS archive includes neither,
so the experimental Zcash path is unavailable from that archive as shipped. Keep
the two engine files beside each other and set `XZPRV_ZINGO_BIN` to the path to
`zingo-cli` (or `zingo-cli.exe` on Windows). Connected ZEC tests also need a
testnet indexer and a public test seed or an existing test wallet.

Run `./xzprv` with no arguments. It prints its version and the commit it was
built from, says which engines it can and cannot reach on your machine, and runs
the checks that need nothing external. It needs no Python, no wallet and no
network. On macOS, Gatekeeper may ask you to confirm the first run; on Windows,
SmartScreen may warn about an unknown publisher. Both are expected for an
unsigned trial build.

## 1. Get the code

```sh
git clone https://github.com/amrhamdy3/XZprv
cd XZprv
git checkout v0.2.5
```

`main` moves ahead of the last tag, so pin the release you are verifying: this
guide is written for `v0.2.5`. `git log --oneline -1` shows
the commit you are on.

## 2. Install it in a throwaway environment

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install .
```

That installs two commands, `xzprv` and `xzprv-acceptance`, and nothing else:
the project has no runtime dependencies.

## 3. See what the harness checks

```sh
xzprv checks
```

Prints the check catalogue: 19 named checks, each with a one-line meaning.

## 4. Run the acceptance harness

```sh
xzprv acceptance
```

Expected, and it exits 0:

```
summary: mock 2 pass / 0 fail; native 0 pass / 0 fail / 3 unavailable
```

The native engines need a Monero binary, and the experimental Zcash adapter needs
a ZEC engine. Without them they report themselves unavailable, which is not a
failure and not a pass: it means this machine cannot produce that evidence.

## 5. See the disclosure warnings

```sh
xzprv exposure --receipt ADDR --view-key full
```

Prints what sharing a view key or reusing an address would reveal, before
anything is shared.

## Optional: the Support Monero panel

```sh
xzprv support                    # the address, a QR code in the terminal, and where it came from
xzprv support --png fund.png     # the same QR code as a file
```

It prints the Monero project's **General Fund** address, the two official pages
it was read from on 15 Dec 2026, and a QR code for it. It cannot pay it: this
build has no send, no signing and no broadcast, so you scan the code or copy the
address into your own wallet. The console shows the same panel, with a **Copy
address** button and **Save QR code as PNG**.

## Optional: the experimental Zcash path, which is out of scope

Zcash is not part of the project's scope. The adapter is still in the code from
earlier work, and this section describes it so the code is not a mystery: nothing
here is promised support.

ZEC address derivation works offline, and that is all the harness proves without
help. Reading a ZEC balance or history needs two things beside the wallet:

1. a lightwalletd indexer, given as `--server` or `XZPRV_ZEC_INDEXER`;
2. `nym-proxy`, the Nym mixnet proxy, in the same directory as the engine
   binary, because this zingolib build refuses a connected session without it.

`zingo-cli` is built with the proxy by the project's own procedure
(`makers run-cli --build-only`, which puts `zingo-cli` and `nym-proxy` side by
side). If the proxy is missing the session refuses to start and says so; the
engine then reports itself unavailable rather than showing a balance of zero.

Check `README.txt` inside the archive to see which engine files it has. With
`zingo-cli` but no `nym-proxy`, address derivation is available offline but ZEC
sync is not. Without `zingo-cli`, neither operation is available from the archive.

## Checking the experimental ZEC path without the console

The desktop console needs GTK. On a server, or in a script, use the CLI:

```sh
export XZPRV_ZEC_TEST_SEED="..."          # or pass --seed-file PATH
xzprv zec balance --server https://testnet.zec.rocks:443 --chain test --birthday 3000000
xzprv zec history --server https://testnet.zec.rocks:443 --chain test --birthday 3000000
```

It prints the per-pool balance block the indexer returned, then the spendable,
pending and total line. `zec history` prints the rows, or says plainly that the
history format is not supported by this build and shows the raw text. Nothing
is signed or broadcast.

Exit codes mean something: 0 read, 2 no indexer configured, 3 `zingo-cli` not
found, 4 the sync failed, 5 no seed. A failed read prints why instead of a zero.

It needs `zingo-cli` with `nym-proxy` beside it: set `XZPRV_ZINGO_BIN` to the
`zingo-cli` in the archive, and keep `nym-proxy` in the same directory.

## Optional: the live Monero proof

Download the official Monero binaries (v0.18.1.0) from
<https://www.getmonero.org/downloads/>, then:

```sh
XZPRV_MONERO_BIN=/path/to/monero-x86_64-linux-gnu-v0.18.1.0 xzprv live-subaddress
```

This starts a local `monerod --regtest --offline` chain on loopback, with no
network peers, mines a throwaway wallet, pays a derived subaddress, restores the
wallet from its seed and compares. It takes about half a minute.

Without the binaries the command prints
`set --monero-bin or XZPRV_MONERO_BIN to the directory with the Monero binaries`
and exits 2. Nothing else in this guide needs them.

## Optional: the console

```sh
xzprv ui
```

Needs GTK 3 through PyGObject (`apt install python3-gi gir1.2-gtk-3.0` on
Debian/Ubuntu) and a display. Without either, it prints a few lines saying what
is missing, including the apt command that fixes it, and exits 2.

## What you just proved, and what you did not

Proved: the package installs, the harness runs, its catalogue is what the README
says, and the native engines tell the truth about themselves on a machine that
cannot run them.

Not proved: recovery on your machine, unless you ran the optional Monero step. No
part of this guide shows funds moving, and none of it is an audit.
