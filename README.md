# XZprv

XZprv is a self-custody wallet project for Monero (XMR) and Zcash (ZEC): a
Python application layer with native wallet engines behind it.

This repository is the **test prototype**. It answers one question: does a
wallet restore return what the chain actually says it should? It is not a
wallet, it holds no funds, and it cannot send anything to a public network.

Read [docs/security-model.md](docs/security-model.md) before anything else. It
states what is proven, what is not, and the boundaries the code keeps.

## Quickstart

`QUICKSTART.md` takes a stranger from a clean Linux box to a passing acceptance
run in five commands, with the optional steps marked. It is verified from a
fresh clone and an empty virtualenv before it is published.

## The native proof you can check yourself

The strongest claim here is native XMR recovery: a wallet mined, spent, and was
restored from its seed, with the balance reproduced from chain arithmetic. That
run needs the official Monero binaries, so CI does it on every push instead of
asking you to trust a number in a document. The job
`native XMR proofs (Monero binaries)` downloads Monero v0.18.1.0 from
downloads.getmonero.org, verifies binaryFate's signing key and the GPG signature
on getmonero's signed hash list, cross-checks the current release binary against
that list, then runs `live-xmr`, `live-ringct` and `live-subaddress` on the
runner. The transcript is kept as the `native-xmr-transcript` artifact of the run
and the verdict is on its summary. Green run:
<https://github.com/amrhamdy3/XZprv/actions/runs/49250126153>.

## Releases

**v0.2.1 is the current release**:
<https://github.com/amrhamdy3/XZprv/releases/tag/v0.2.1>. Its notes carry the
measured counts and the SHA256 of both source archives, and the counts were
re-measured inside the tagged archive rather than in a working tree. `main` moves
ahead of the last tag, so `QUICKSTART.md` pins the tag it was verified against.
v0.1.0 was the first tag, with 135 tests; v0.2.0 packaged the quickstart and v0.2.1 ships the fixtures inside the wheel. It is a test-only prototype; the
release does not change that.

## In development (not yet published)

A hybrid post-quantum prototype (X25519 with ML-KEM, Ed25519 with ML-DSA) and its
benchmark are being built in a separate private repository while they are
unfinished. They are not part of this repository and are not published yet.
Nothing in this repository depends on them, and no claim here rests on them.

## Ownership and licence

XZprv is Amr Hamdy's project. All rights in this repository and in the software
it contains are his, and it is released under the MIT licence. Copyright (c)
2026 Amr Hamdy. See `LICENSE`; every source file the project owns carries the
same two-line header.

## What works today

| area | state |
| --- | --- |
| recovery acceptance harness | working, 19 named checks, each with a stated meaning (`xzprv checks`) |
| native XMR recovery | **proven** on a throwaway local testnet chain: address, balance, split and every history row, including a real spend |
| native ZEC recovery | **address derivation proven, and only that**. The ZEC engine runs as a separate process (zingo-cli, built from zingolib v8.0.0) behind the same boundary as the XMR adapter. With public BIP-39 test vectors, on the mainnet chain argument (the evidence records `--chain mainnet`), it derives the address the fixture expects, and a deliberately wrong fixture fails on `primary_address_recovered` and `address_set_matches`. **Not proven**: funds, chain sync, a recovered balance or history with any activity, or production recovery |
| graphical console | working (GTK 3), clearly marked test-only |
| signing, broadcasting, mainnet | **absent by design** |

## Run it

```sh
python3 -m xzprv checks                 # what each acceptance check proves
python3 -m xzprv acceptance             # run the harness over every known engine
python3 -m xzprv acceptance --only-mock # synthetic engines only, no wallet needed
XZPRV_MONERO_BIN=/path/to/monero-x86_64-linux-gnu-v0.18.1.0 python3 -m xzprv live-ringct
                                        # the same check with RingCT on: hidden amounts
XZPRV_MONERO_BIN=/path/to/monero-x86_64-linux-gnu-v0.18.1.0 python3 -m xzprv live-subaddress
                                        # subaddresses: receive to a derived address, restore, compare
python3 -m xzprv exposure --receipt ADDR --view-key full
                                        # what an operation would disclose, before it happens
python3 -m xzprv ui                     # the test console (needs GTK 3 through PyGObject and a display)
make test                               # 139 tests, no wallet, no network (5 skip without the binaries)
```

On a headless machine the console prints one line saying it needs a display and
exits 2, rather than a GTK traceback. To photograph it from the X server
(Xvfb + `xwd` + Pillow):

```sh
make capture-ui                          # every state it can reach
XZPRV_MONERO_BIN=... python3 -m xzprv ui --auto --only-live   # just the live state
```

The live check needs the official Monero binaries and is opt-in:

```sh
XZPRV_MONERO_BIN=/path/to/monero-x86_64-linux-gnu-v0.18.5.5 python3 -m xzprv live-xmr
```

It starts `monerod --testnet --offline` on random loopback ports, mines a
throwaway wallet, spends from it to a second throwaway wallet, then asks the
official `monero-wallet-rpc` to restore the first wallet from its seed and
compares the result against values read from the chain.

Requires Python 3.10 or newer. The harness needs nothing else; the console needs
GTK 3 through PyGObject.

## Layout

```
xzprv/
  cli.py             one entry point: checks, acceptance, live-xmr, ui
  models.py          integer-only atomic amounts, balances, history rows, snapshots
  fixtures.py        fixture loading and safety validation
  acceptance.py      the harness, its named checks and the check catalogue
  engines/
    base.py          the engine boundary: keys and signing live behind it
    mock.py          synthetic engine, always labelled as mock
    xmr_rpc.py       monero-wallet-rpc adapter: restore, scan, read, clean up
    zec_process.py   zingo-cli adapter: runs the ZEC engine as a separate process
    zec_native.py    librustzcash adapter: reports unavailable, never fakes data
  exposure.py        disclosure warnings: address reuse, address export, view keys
  live/xmr_testnet.py  throwaway local chain: mine, spend, read chain facts
  live/xmr_ringct.py   the same chain with RingCT on: hidden amounts
  live/xmr_subaddress.py  recovery of a wallet funded only through a subaddress
  ui/app.py          the test console
docs/                architecture, acceptance plan, security model, status
tests/               the harness's own failure modes, the security boundaries, and
                     the engine adapters
```

## Test vectors only, never a real wallet seed

The ZEC adapter runs `zingo-cli`, and `zingo-cli` accepts the seed as a
command-line argument. While that command runs, the seed is visible in the
process list to any other process on the machine. That is a weakness of this
route, not of the test.

XZprv is a self-custody wallet project for Monero (XMR) and Zcash (ZEC): a
Python application layer with native wallet engines behind it.

This repository is the **test prototype**. It answers one question: does a
wallet restore return what the chain actually says it should? It is not a
wallet, it holds no funds, and it cannot send anything to a public network.

Read [docs/security-model.md](docs/security-model.md) before anything else. It
states what is proven, what is not, and the boundaries the code keeps.

## Quickstart

`QUICKSTART.md` takes a stranger from a clean Linux box to a passing acceptance
run in five commands, with the optional steps marked. It is verified from a
fresh clone and an empty virtualenv before it is published.

## The native proof you can check yourself

The strongest claim here is native XMR recovery: a wallet mined, spent, and was
restored from its seed, with the balance reproduced from chain arithmetic. That
run needs the official Monero binaries, so CI does it on every push instead of
asking you to trust a number in a document. The job
`native XMR proofs (Monero binaries)` downloads Monero v0.18.1.0 from
downloads.getmonero.org, verifies binaryFate's signing key and the GPG signature
on getmonero's signed hash list, cross-checks the current release binary against
that list, then runs `live-xmr`, `live-ringct` and `live-subaddress` on the
runner. The transcript is kept as the `native-xmr-transcript` artifact of the run
and the verdict is on its summary. Green run:
<https://github.com/amrhamdy3/XZprv/actions/runs/49250126153>.

## Releases

**v0.2.1 is the current release**:
<https://github.com/amrhamdy3/XZprv/releases/tag/v0.2.1>. Its notes carry the
measured counts and the SHA256 of both source archives, and the counts were
re-measured inside the tagged archive rather than in a working tree. `main` moves
ahead of the last tag, so `QUICKSTART.md` pins the tag it was verified against.
v0.1.0 was the first tag, with 135 tests; v0.2.0 packaged the quickstart and v0.2.1 ships the fixtures inside the wheel. It is a test-only prototype; the
release does not change that.

## In development (not yet published)

A hybrid post-quantum prototype (X25519 with ML-KEM, Ed25519 with ML-DSA) and its
benchmark are being built in a separate private repository while they are
unfinished. They are not part of this repository and are not published yet.
Nothing in this repository depends on them, and no claim here rests on them.

## Ownership and licence

XZprv is Amr Hamdy's project. All rights in this repository and in the software
it contains are his, and it is released under the MIT licence. Copyright (c)
2026 Amr Hamdy. See `LICENSE`; every source file the project owns carries the
same two-line header.

## What works today

| area | state |
| --- | --- |
| recovery acceptance harness | working, 19 named checks, each with a stated meaning (`xzprv checks`) |
| native XMR recovery | **proven** on a throwaway local testnet chain: address, balance, split and every history row, including a real spend |
| native ZEC recovery | **address derivation proven, and only that**. The ZEC engine runs as a separate process (zingo-cli, built from zingolib v8.0.0) behind the same boundary as the XMR adapter. With public BIP-39 test vectors, on the mainnet chain argument (the evidence records `--chain mainnet`), it derives the address the fixture expects, and a deliberately wrong fixture fails on `primary_address_recovered` and `address_set_matches`. **Not proven**: funds, chain sync, a recovered balance or history with any activity, or production recovery |
| graphical console | working (GTK 3), clearly marked test-only |
| signing, broadcasting, mainnet | **absent by design** |

## Run it

```sh
python3 -m xzprv checks                 # what each acceptance check proves
python3 -m xzprv acceptance             # run the harness over every known engine
python3 -m xzprv acceptance --only-mock # synthetic engines only, no wallet needed
XZPRV_MONERO_BIN=/path/to/monero-x86_64-linux-gnu-v0.18.1.0 python3 -m xzprv live-ringct
                                        # the same check with RingCT on: hidden amounts
XZPRV_MONERO_BIN=/path/to/monero-x86_64-linux-gnu-v0.18.1.0 python3 -m xzprv live-subaddress
                                        # subaddresses: receive to a derived address, restore, compare
python3 -m xzprv exposure --receipt ADDR --view-key full
                                        # what an operation would disclose, before it happens
python3 -m xzprv ui                     # the test console (needs GTK 3 through PyGObject and a display)
make test                               # 139 tests, no wallet, no network (5 skip without the binaries)
```

On a headless machine the console prints one line saying it needs a display and
exits 2, rather than a GTK traceback. To photograph it from the X server
(Xvfb + `xwd` + Pillow):

```sh
make capture-ui                          # every state it can reach
XZPRV_MONERO_BIN=... python3 -m xzprv ui --auto --only-live   # just the live state
```

The live check needs the official Monero binaries and is opt-in:

```sh
XZPRV_MONERO_BIN=/path/to/monero-x86_64-linux-gnu-v0.18.5.5 python3 -m xzprv live-xmr
```

It starts `monerod --testnet --offline` on random loopback ports, mines a
throwaway wallet, spends from it to a second throwaway wallet, then asks the
official `monero-wallet-rpc` to restore the first wallet from its seed and
compares the result against values read from the chain.

Requires Python 3.10 or newer. The harness needs nothing else; the console needs
GTK 3 through PyGObject.

## Layout

```
xzprv/
  cli.py             one entry point: checks, acceptance, live-xmr, ui
  models.py          integer-only atomic amounts, balances, history rows, snapshots
  fixtures.py        fixture loading and safety validation
  acceptance.py      the harness, its named checks and the check catalogue
  engines/
    base.py          the engine boundary: keys and signing live behind it
    mock.py          synthetic engine, always labelled as mock
    xmr_rpc.py       monero-wallet-rpc adapter: restore, scan, read, clean up
    zec_process.py   zingo-cli adapter: runs the ZEC engine as a separate process
    zec_native.py    librustzcash adapter: reports unavailable, never fakes data
  exposure.py        disclosure warnings: address reuse, address export, view keys
  live/xmr_testnet.py  throwaway local chain: mine, spend, read chain facts
  live/xmr_ringct.py   the same chain with RingCT on: hidden amounts
  live/xmr_subaddress.py  recovery of a wallet funded only through a subaddress
  ui/app.py          the test console
docs/                architecture, acceptance plan, security model, status
tests/               the harness's own failure modes, the security boundaries, and
                     the engine adapters
```

## Test vectors only, never a real wallet seed

The ZEC adapter runs `zingo-cli`, and `zingo-cli` accepts the seed as a
command-line argument. While that command runs, the seed is visible in the
process list to any other process on the machine. That is a weakness of this
route, not of the test.

So the adapter is for public and synthetic test vectors only, and it enforces
that: the environment variable holding the seed must have `TEST` in its name
(`XZPRV_ZEC_TEST_SEED`), and any other name is refused before the engine starts.
Putting a real wallet seed into a variable named as a test seed is a deliberate
act, not a slip. A production integration needs a different hand-off, and this
build does not pretend to have one.

## The rule this build is built around

A restore is not accepted because the same address appeared. It is accepted when
the recovered wallet returns the expected balance and the expected history,
including the change outputs from earlier spends. That rule came out of a
13 Dec 2026 finding on Cake v6.6.1, whose restore path calls `newAccount` with
`useInternal` true and still carries a warning about importing a Zashi wallet.

Every expected value in the live check comes from the chain, not from the wallet
under test: coinbase outputs read through the daemon, the spend transaction's
fee and its change, and the 60-block lock rule.

## What a passing run does not mean

A mock pass exercises the models, the harness and the reporting path. It is not
evidence that XMR or ZEC recovery works. A native XMR pass is evidence for the
case it ran. On the testnet run the amounts are visible because the chain is
young, and change is verified through the balance because the engine does not
report change as a history row. On the regtest run RingCT is active, so the
amounts are hidden and the change is verified by spending it after a restore.
Neither run is evidence of production readiness.

On ZEC the proven surface is narrow and worth stating precisely: offline address
derivation through a real zingo-cli process, on the mainnet chain argument, from public test
vectors, with a wrong-address control that fails. Nothing about funds, chain
sync, a recovered balance, a recovered history with any activity in it, or
production recovery has been shown, because no indexer was configured and no
funds exist. The adapter reports zero rather than guessing.

## Licence

MIT. Copyright (c) 2026 Amr Hamdy, who owns the project and all rights in it.
See `LICENSE`.

## ملخص بالعربي

المشروع ده نسخة اختبار لمحفظة XZprv: بيقيس حاجة واحدة بدقة، هل استرداد المحفظة
بيرجّع نفس العنوان والرصيد والسجل اللي الشبكة بتقوله. استرداد XMR اتأكد بمحرك
Monero الرسمي على شبكة اختبار محلية معزولة، بما فيها عملية صرف حقيقية ومخرجات
الباقي. من ZEC اتأكد جزء واحد بس: اشتقاق العنوان من بذرة اختبارية عامة على شبكة
الاختبار، من خلال zingo-cli حقيقي في عملية منفصلة، ومعاه اختبار بعنوان غلط
بيرفض. الأرصدة والسجل والمزامنة لسه ما اتأكدوش. مفيش أموال حقيقية، ولا شبكة
عامة، ولا توقيع، ولا إرسال. الحدود والتفاصيل في `docs/security-model.md`.
