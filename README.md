# XZprv

XZprv is a self-custody wallet project for Monero (XMR): a Python application
layer with a native wallet engine behind it.

The project's scope is Monero. An experimental Zcash path (zingo-cli behind a
process boundary) is still in the code from earlier work, and the pages below
still describe it accurately, but it is not part of the project's scope any
more: nothing here promises Zcash support and the roadmap does not include it.

Project page: <https://xzprv.pages.dev/>

This repository is the **test prototype**. It answers one question: does a
wallet restore return what the chain actually says it should? It is not a
wallet, it holds no funds, and it cannot send anything to a public network.

Read [docs/security-model.md](docs/security-model.md) before anything else. It
states what is proven, what is not, and the boundaries the code keeps.
[docs/scope-and-roadmap.md](docs/scope-and-roadmap.md) records what this project
is and is not trying to become, and what was considered and dropped.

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

The experimental Zcash path, kept from earlier work and out of scope, has its
own job, `ZEC address derivation (zingo-cli)`: it builds `zingo-cli` from
zingolabs/zingolib at tag `zingolib_v8.0.0`, derives the address for a public
BIP-39 English test vector,
and then runs the ZEC engine twice, once against the address recorded in
`evidence/zec-live-acceptance.json` (must pass) and once against the same
address with one character changed (must fail). ZEC balances and sync are covered by a
separate job that opens a real session through the Nym mixnet against a public
testnet indexer and reads a balance through the shipped CLI. ZEC history is
**not** covered: the `transactions` format has not been seen in a real run yet.
Green run: <https://github.com/amrhamdy3/XZprv/actions/runs/49255597557>.

## Releases

**v0.2.5 is the current release**: <https://github.com/amrhamdy3/XZprv/releases/tag/v0.2.5>. It includes four desktop archives,
a Python wheel, a source distribution and `SHA256SUMS.txt`. Each desktop executable
was run on its target OS in the [release workflow](https://github.com/amrhamdy3/XZprv/actions/runs/49505865510).
The Windows x64, Linux x86_64 and macOS arm64 archives include `zingo-cli` and `nym-proxy`. The Intel macOS archive includes neither, so the experimental Zcash path is unavailable from that archive as shipped.
See `QUICKSTART.md` for how to point `xzprv` at the engine. Bundling the files does
not prove ZEC sync on every OS. Run the binary without arguments for its build
version, engine availability and offline acceptance checks.

v0.1.0 was the first tag, with 135 tests; v0.2.0 packaged the quickstart, v0.2.1
put the fixtures inside the wheel, v0.2.2 added the prebuilt binaries, v0.2.3
switched to per-platform archives, v0.2.4 added the `xzprv zec` commands, and v0.2.5 added the Windows ZEC
executables and a packaging check that blocks an incomplete Windows release. It
is a test-only prototype; the release does not change that.

## Published separately

A hybrid post-quantum prototype (X25519 with ML-KEM, Ed25519 with ML-DSA) and its
benchmark live in their own repository, published at
<https://github.com/amrhamdy3/xzprv-pq>: v0.1.0-demo.3, with trial demo binaries
for Linux, Windows and macOS. It is not part of this repository and nothing here
depends on it, so no claim on this page rests on it.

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
| experimental Zcash path (out of scope) | **kept in the code, not part of the project's scope**. The engine runs as a separate process (zingo-cli, built from zingolib v8.0.0) behind the same boundary as the XMR adapter, and what it proves is narrow: offline address derivation from public BIP-39 test vectors, on the mainnet chain argument (the evidence records `--chain mainnet`), with a deliberately wrong fixture failing on `primary_address_recovered` and `address_set_matches`. **Not proven**: funds, chain sync, a recovered balance or history with any activity, or production recovery. No Zcash support is promised and none is planned |
| graphical console | working (GTK 3), clearly marked test-only |
| Support Monero panel | working, display only: the Monero project's General Fund address, a QR code and a copy button. No send, no signing, no broadcast, and no funds accepted by this build |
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
python3 -m xzprv support                # the Monero project's donation address, with a QR code
python3 -m xzprv ui                     # the test console (needs GTK 3 through PyGObject and a display)
make test                               # 265 tests, no wallet, no network (56 skip without the backup extra, 5 without the Monero binaries)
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

## Support Monero

The command line and the console carry one donation panel: the **Monero
project's General Fund** address, published by the Monero project itself, with a
QR code and an address block you can copy.

```sh
python3 -m xzprv support                # the address, a QR code drawn in the terminal, and its sources
python3 -m xzprv support --no-qr        # the address and its sources, without the code
python3 -m xzprv support --png fund.png # the same QR code written to a file
```

What it is: the general fund of the Monero project, at
<https://www.getmonero.org/get-started/contributing/> and
<https://ccs.getmonero.org/donate/>, both read on 15 Dec 2026 and both printing
the same address. What it is not: this author's address, and not something this
build can pay. There is no send, no signing and no broadcast anywhere in this
prototype, so the panel shows the address and you pay from your own wallet. In
the console the address sits in a read-only field with a **Copy address** button,
and **Save QR code as PNG** writes the code to a file.

The QR code is generated by this repository, because the project has no
dependencies: byte mode, version 5, error-correction level L, one block, written
out as half blocks for a terminal or as a grayscale PNG. `tests/test_qr.py` holds
the matrix to a hash that was checked module for module against two independent
encoders, and the rendered PNG was read back to the address by a decoder.

## Layout

```
xzprv/
  cli.py             one entry point: checks, acceptance, live-xmr, live-ringct,
                     live-subaddress, exposure, zec, support, ui
  qr.py              a QR encoder and PNG writer, standard library only
  support.py         the Support Monero panel: one verified address, display only
  models.py          integer-only atomic amounts, balances, history rows, snapshots
  fixtures.py        fixture loading and safety validation
  acceptance.py      the harness, its named checks and the check catalogue
  engines/
    base.py          the engine boundary: keys and signing live behind it
    mock.py          synthetic engine, always labelled as mock
    xmr_rpc.py       monero-wallet-rpc adapter: restore, scan, read, clean up
    zec_process.py   zingo-cli adapter, experimental and out of scope: runs the
                     ZEC engine as a separate process
    zec_native.py    librustzcash adapter, experimental and out of scope: reports
                     unavailable, never fakes data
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

The experimental Zcash adapter runs `zingo-cli`, and `zingo-cli` accepts the seed
as a command-line argument. While that command runs, the seed is visible in the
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
evidence that XMR recovery works. A native XMR pass is evidence for the
case it ran. On the testnet run the amounts are visible because the chain is
young, and change is verified through the balance because the engine does not
report change as a history row. On the regtest run RingCT is active, so the
amounts are hidden and the change is verified by spending it after a restore.
Neither run is evidence of production readiness.

On the experimental Zcash path the proven surface is narrow and worth stating
precisely: offline address derivation through a real zingo-cli process, on the
mainnet chain argument, from public test vectors, with a wrong-address control
that fails. Nothing about funds, chain sync, a recovered balance, a recovered
history with any activity in it, or production recovery has been shown, because
no indexer was configured and no funds exist. The adapter reports zero rather
than guessing. It is described here because the code is still in the tree, not
because Zcash is part of the project.

## Licence

MIT. Copyright (c) 2026 Amr Hamdy, who owns the project and all rights in it.
See `LICENSE`.

## ملخص بالعربي

المشروع ده نسخة اختبار لمحفظة XZprv: بيقيس حاجة واحدة بدقة، هل استرداد المحفظة
بيرجّع نفس العنوان والرصيد والسجل اللي الشبكة بتقوله. استرداد XMR اتأكد بمحرك
Monero الرسمي على شبكة اختبار محلية معزولة، بما فيها عملية صرف حقيقية ومخرجات
الباقي. المشروع بقى لمونيرو بس. مسار ZEC التجريبي لسه موجود في الكود من شغل
قديم، واتأكد منه جزء واحد بس: اشتقاق العنوان من بذرة اختبارية عامة، من خلال
zingo-cli حقيقي في عملية منفصلة، ومعاه اختبار بعنوان غلط بيرفض. المسار ده بره
نطاق المشروع، ومش وعد بدعم Zcash، والأرصدة والسجل والمزامنة ما اتأكدوش. مفيش
أموال حقيقية، ولا شبكة عامة، ولا توقيع، ولا إرسال. الحدود والتفاصيل في
`docs/security-model.md`.

وفيه لوحة «Support Monero» في الـ CLI والكونسول بتعرض عنوان الصندوق العام
(General Fund) بتاع مشروع مونيرو مع كود QR وزر نسخ، والعنوان متأكد منه من
صفحتين رسميتين بتاريخ 15 ديسمبر 2026. دي للعرض بس: النسخة دي مش بتبعت ولا
بتوقّع، فإنت اللي بتبعت من محفظتك.
