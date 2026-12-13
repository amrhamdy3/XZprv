# XZprv

XZprv is a self-custody wallet project for Monero (XMR) and Zcash (ZEC), with a
Python application layer and native wallet engines behind it.

This repository currently contains the **first milestone**: the Python scaffold
and a synthetic, offline recovery acceptance harness. It holds no wallet engine,
no key material and no chain access yet.

## What is here

```
xzprv/
  models.py            integer-only amounts, balance, history rows, snapshots
  fixtures.py          fixture loading and safety validation
  acceptance.py        the recovery acceptance harness and its CLI
  engines/
    base.py            the engine boundary (keys and signing live behind it)
    mock.py            synthetic fixture engine, always labelled as mock
    xmr_rpc.py         monero-wallet-rpc: recovery from a seed in a throwaway wallet
    zec_native.py      librustzcash adapter: reports unavailable, never fakes data
    registry.py        which engines this build knows about
  live/xmr_testnet.py  throwaway local testnet chain, mining, chain-derived fixture
  ui/                  the test console (GTK 3), clearly marked test-only
tests/                 48 tests, including the harness's own failure modes
docs/                  architecture, acceptance plan, current status
```

## Run it

```sh
make test        # unit tests, no network, no wallet (live tests skip)
make acceptance  # acceptance report for every known engine
make live-xmr    # native XMR recovery on a throwaway local testnet chain
make ui          # the test console window
```

`make live-xmr` and the live test need the official Monero binaries:

```sh
XZPRV_MONERO_BIN=/path/to/monero-x86_64-linux-gnu-v0.18.5.5 make live-xmr
```

Requires Python 3.10 or newer. The harness and the tests need nothing else. The
UI needs GTK 3 through PyGObject (`python3-gi`), which is how it runs here.

## The rule this milestone is built around

A restore is not accepted because the same address appeared. It is accepted when
the recovered wallet returns the expected balance and the expected history,
including the change outputs from earlier spends. That rule came out of the
13 Dec 2026 finding on Cake v6.6.1, whose restore path calls `newAccount` with
`useInternal` true and still carries a warning about importing a Zashi wallet.

The harness therefore checks, for every engine and fixture: address set,
balance total and split, every history row, the presence and identity of change
outputs, balance-from-history reconciliation when the fixture declares a rule,
and repeatability of the recovery.

## What a passing run does not mean

A mock pass exercises the models, the harness and the reporting path. It is not
evidence that XMR or ZEC recovery works. Both native adapters report themselves
unavailable today, and the harness prints that as `UNAVAILABLE`, not as a pass.

## Safety stance for this stage

- No mainnet, no real funds, no signing, no broadcasting.
- No cryptography in this repository: no key derivation, no address encoding, no
  transaction building.
- No secret material in fixtures. A fixture may reference a seed, never contain
  one, and a non-synthetic fixture is rejected at load time.
- No network calls in the harness; a test blocks `socket.connect` and asserts the
  suite still passes.
- The Monero adapter refuses any non-loopback RPC host, because the wallet RPC
  holds spending authority.

## ملخص بالعربي

المحتوى الحالي هو أول مرحلة: هيكل بايثون + اختبار استرداد شغّال على بيانات
اصطناعية فقط. مفيش محرك محفظة حقيقي، ولا مفاتيح، ولا شبكة. نجاح الاختبار
بأدوات المحاكاة معناه إن الهيكل والاختبارات سليمة، مش إن الاسترداد الحقيقي
بيشتغل. تفاصيل الخطة والمرحلة الجاية في `docs/acceptance-plan.md`.
