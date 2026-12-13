# XZprv

XZprv is a self-custody wallet project for Monero (XMR) and Zcash (ZEC): a
Python application layer with native wallet engines behind it.

This repository is the **test prototype**. It answers one question: does a
wallet restore return what the chain actually says it should? It is not a
wallet, it holds no funds, and it cannot send anything to a public network.

Read [docs/security-model.md](docs/security-model.md) before anything else. It
states what is proven, what is not, and the boundaries the code keeps.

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
| recovery acceptance harness | working, 18 named checks, each with a stated meaning (`xzprv checks`) |
| native XMR recovery | **proven** on a throwaway local testnet chain: address, balance, split and every history row, including a real spend |
| native ZEC recovery | **not integrated**: the adapter reports unavailable with a reason; the engine choice is an open decision |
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
python3 -m xzprv ui                     # the test console
make test                               # 57 tests, no wallet, no network
```

To photograph the console from the X server (Xvfb + `xwd` + Pillow):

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
    zec_native.py    librustzcash adapter: reports unavailable, never fakes data
  live/xmr_testnet.py  throwaway local chain: mine, spend, read chain facts
  ui/app.py          the test console
docs/                architecture, acceptance plan, security model, status
tests/               56 tests, including the harness's own failure modes
```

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

## Licence

MIT. Copyright (c) 2026 Amr Hamdy, who owns the project and all rights in it.
See `LICENSE`.

## ملخص بالعربي

المشروع ده نسخة اختبار لمحفظة XZprv: بيقيس حاجة واحدة بدقة، هل استرداد المحفظة
بيرجّع نفس العنوان والرصيد والسجل اللي الشبكة بتقوله. استرداد XMR اتأكد بمحرك
Monero الرسمي على شبكة اختبار محلية معزولة، بما فيها عملية صرف حقيقية ومخرجات
الباقي. ZEC لسه مش متوصل بأي محرك. مفيش أموال حقيقية، ولا شبكة عامة، ولا توقيع،
ولا إرسال. الحدود والتفاصيل في `docs/security-model.md`.
