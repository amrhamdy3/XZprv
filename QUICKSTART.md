# Quickstart: verify XZprv yourself

Ten minutes on a clean Linux box, no wallet, no funds, no keys. You will install
the package in a throwaway environment and run the checks the project claims.

XZprv is a test-only prototype: stagenet by default, mainnet only with an
explicit opt-in. Nothing below touches real money.

You need: Linux, Python 3.11 or newer (`python3 --version`), `git`, and network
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
git checkout v0.4.4
```

`main` moves ahead of the last tag, so pin the release you are verifying: this
guide is written for `v0.4.4`. `git log --oneline -1` shows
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
summary: mock 1 pass / 0 fail; native 0 pass / 0 fail / 1 unavailable
```

The native engine needs a Monero binary. Without it, it reports itself
unavailable, which is not a failure and not a pass: it means this machine cannot
produce that evidence.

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
it was read from on 15 Dec 2026, and a QR code for it. It cannot pay it: sending
is `xzprv send`, so you scan the code or copy the address into your own wallet.
The console shows the same panel, with a **Copy address** button and **Save QR
code as PNG**.

## Optional: the sealed backup

```sh
python3 -m pip install 'xzprv[backup]'
xzprv backup keygen --out key.bin --public-out pub.txt
xzprv backup seal --to pub.txt --in a-file-of-yours --out sealed.bin
xzprv backup describe --in sealed.bin   # prints the fingerprint to pin
xzprv backup open --key key.bin --in sealed.bin --out recovered \
  --expect-fingerprint <the fingerprint `describe` printed>
```

The container is sealed to X25519 and ML-KEM-768 at once, so it opens only if
both halves are broken. It is experimental and not audited, it seals a file and
not the wallet, and the two libraries it needs are what the extra installs.
`key.bin` is the secret key: nothing opens the container without it.

## Optional: the live Monero proof

Download the official Monero binaries (v0.18.5.5) from
<https://www.getmonero.org/downloads/>, then:

```sh
XZPRV_MONERO_BIN=/path/to/monero-x86_64-linux-gnu-v0.18.5.5 xzprv live-subaddress
```

This starts a local `monerod --regtest --offline` chain on loopback, with no
network peers, mines a throwaway wallet, pays a derived subaddress, restores the
wallet from its seed and compares. It takes about 45 seconds.

Without the binaries the command prints
`set --monero-bin or XZPRV_MONERO_BIN to the directory with the Monero binaries`
and exits 2. Nothing else in this guide needs them.

## Optional: the wallet commands

`address`, `receive`, `send`, `new`, `export-seed`, `restore` and `set-password`
touch a wallet, so they need the Monero binaries as well (the wallet lives in
`monero-wallet-rpc`) and a node to talk to. With `XZPRV_MONERO_BIN` set as above:

```sh
xzprv new --wallet demo                      # a wallet file, and the seed to write down
xzprv address --wallet demo                  # its address, with a QR code
xzprv receive --wallet demo --watch --expect 0.5      # wait for a payment to arrive
xzprv send --wallet demo --to ADDR --amount 0.25 --dry-run   # what it would do, and the fee
xzprv send --wallet demo --to ADDR --amount 0.25 --yes       # build, sign and relay
xzprv set-password --wallet demo             # set or change the password
xzprv export-seed --wallet demo --out seed.txt        # the seed, at mode 0600
xzprv restore --wallet back --seed-file seed.txt --height H  # rebuild from the seed
```

`--height H` is the block height the wallet was created at; `restore` rescans
from there. Stagenet is the default network for every one of these, and mainnet
needs `--accept-mainnet-risk` and prints the warning it asks you to read first.
`send` signs and relays inside the engine and refuses without `--yes`;
`--dry-run` shows the transaction and the fee without sending it. `export-seed`
refuses on a wallet with no password until `set-password` has set one, and it
writes the seed only to a path that does not exist yet. Both `export-seed` and
`set-password` ask on the terminal, so they need one: input that is not a
terminal is refused with a line saying so, not a traceback.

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
part of this guide shows funds moving, and none of it is an audit. The wallet
commands above are documented, not exercised by this guide: nothing here creates
or spends funds, and on mainnet they are untested.
