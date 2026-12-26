<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://xzprv.pages.dev/brand/xzprv-wordmark-reverse.svg">
    <img src="https://xzprv.pages.dev/brand/xzprv-wordmark.svg" alt="XZprv" width="420">
  </picture>
</p>

# XZprv

XZprv is a self-custody wallet project for Monero (XMR): a Python application
layer with a native wallet engine behind it. Monero is the whole of its scope.

Project page: <https://xzprv.pages.dev/>

This repository is the **test prototype**. It answers one question: does a
wallet restore return what the chain actually says it should? It is a wallet
you can be paid with and pay from on stagenet; it holds no funds of its own,
nothing here has been audited, and the desktop binaries are unsigned.

It is not production ready, and it is not a wallet to keep money in. Mainnet
sending is refused unless you pass `--accept-mainnet-risk` and read the warning
it prints, and it is untested even then.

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
`native XMR proofs (Monero binaries)` downloads Monero v0.18.5.5 from
downloads.getmonero.org, verifies binaryFate's signing key and the GPG signature
on getmonero's signed hash list, cross-checks the current release binary against
that list, then runs `live-xmr`, `live-ringct`, `live-subaddress` and `demo-wrong-offset`
on the runner. The transcript is kept as the `native-xmr-transcript` artifact of
the run and the verdict is on its summary. Green run:
<https://github.com/amrhamdy3/XZprv/actions/runs/50508954774>.

## The quiet failure, caught

A wallet restored without the seed offset it was made with is a different valid
wallet with a zero balance. One command shows what this build does about that,
on a throwaway local stagenet chain with the official binaries: it creates a
wallet with an offset, pays it, restores the same 25 words without the offset,
and prints both addresses and a refusal instead of a zero balance.

```bash
XZPRV_MONERO_BIN=<the release directory> python3 -m xzprv demo-wrong-offset
```

The commands, the exact output and what to conclude are in
[docs/demo-wrong-offset.md](docs/demo-wrong-offset.md); the captured run is
`evidence/wrong-offset-demo.json`, and `tests/test_demo_wrong_offset.py` fails
if either stops matching what the tool prints.

## Releases

**v0.4.3 is the current release**:
<https://github.com/amrhamdy3/XZprv/releases/tag/v0.4.3>. v0.4.0 is the release that
makes the wallet receive and send, and it carries the seed path (`new`,
`export-seed`, `restore`, `set-password`). The restore matrix and the
wrong-offset demo are on `main` since that tag, not in it. The release includes
four desktop archives, a Python wheel, a source distribution and
`SHA256SUMS.txt`. Each desktop executable is run on its target OS by the release
workflow before its archive is published.

`main` at `92b7fcb` runs 766 tests. With the backup extra installed and no
Monero binaries, 47 skip: 45 need the official Monero binaries and 2 need GTK
and a display. Without that extra, 203 skip, because 156 more of them need it.
Measured with `make test` on a clean checkout of that commit.

v0.4.2's own numbers, measured at the tag `v0.4.2` (commit 8667060): 498 tests.
With the backup extra installed and no Monero binaries, 47 skip: 45 need the
official Monero binaries and 2 need GTK and a display. Without that extra as
well, 106 skip, because 59 more of them need it. A skip is a test this machine
could not run, not a test that passed. The tag is named because these numbers
were once v0.4.0's, carried over by hand: 383 tests and 90 skips (31 with the
extra) are what that earlier tree measures, not this one.

The version in this tree is 0.4.3, and its release notes record what changed in
it. From 0.3.0 on, each desktop archive carries the `xzprv` executable and a
short `README.txt`, and nothing else. Run the binary without arguments for its
build version, engine availability and offline acceptance checks.

v0.1.0 was the first tag, with 135 tests; v0.2.0 packaged the quickstart, v0.2.1
put the fixtures inside the wheel, v0.2.2 added the prebuilt binaries, v0.2.3
switched to per-platform archives, and v0.2.4 and v0.2.5 added further
command-line and Windows packaging work. v0.3.0 brought the post-quantum
prototype into the repository, the sealed backup and the signature-scheme seam;
v0.3.1 fixed the console and made its CI job fail when the console tests skip;
v0.4.0 added receive and send on stagenet. It is a test-only prototype; the
release does not change that.

## Published separately

The post-quantum work lives in its own public, MIT-licensed repository:
<https://github.com/amrhamdy3/xzprv-pq>. It is an experimental prototype of a
post-quantum layer for a wallet like this one: X25519 with ML-KEM-768 for key
agreement and Ed25519 with ML-DSA-65 for signatures, with its specification, its
benchmark and trial demo binaries for Linux, Windows and macOS (v0.1.0-demo.3).
It is a research prototype: not a wallet, not a security claim, and not audited.

**This wallet does not import it and does not depend on it.** Nothing in this
repository needs it to build, install or run, and no claim on this page rests on
it. It holds no wallet keys, reads no wallet file and cannot spend: it exists to
show, with tests and numbers, what a post-quantum path would cost and where it
would sit in a wallet that is not post-quantum today.

What this build does ship is its own sealed-container code, `xzprv/backup`
(`python3 -m xzprv backup`, behind the optional `backup` extra). Its key agreement
follows the transcript in that repository's `docs/spec.md` section 3, and the
container layout is section 3 of its `docs/vault.md` on the `vault-ml-kem`
branch; `docs/backup-format.md` here describes the same format with the tests
that hold it. The primitive libraries are third-party, `cryptography` and
`pqcrypto`, installed by that same extra.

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
| graphical console | working (GTK 3), clearly marked test-only |
| Support Monero panel | working, display only: the Monero project's General Fund address, a QR code and a copy button. The panel is display only: it cannot pay the address, and it holds no key |
| signing, broadcasting | working: `xzprv send` builds, signs and relays inside the engine, on stagenet by default |
| sending, proven | **stagenet only**: a real payment in and a real payment out on a throwaway local stagenet chain, 22 named checks in `evidence/stagenet-send.json` |
| sealed backup | experimental, not audited: `python3 -m xzprv backup` seals a file to a key agreement that is a suite slot, not a fixed scheme. Suite 1 is X25519 with ML-KEM-768 in container version 1, and that is what ships. Suite 2 is X25519 with HQC-128 in version 2, carried to prove the slot is a slot rather than because HQC was chosen. A container opens only if both halves of its own suite are broken. It needs the optional `backup` extra, and it seals files, not the wallet |
| seed formats | reads a legacy 25-word phrase, a 16-word polyseed and a passphrase-encrypted seed; restoring a polyseed is not possible with any released engine, because none reads a 16-word phrase. A build of monero master restores one on a private chain, in [docs/restore-matrix.md](docs/restore-matrix.md) |
| restore matrix | working: four kinds of seed, three of them restored and checked against the chain, the fourth recorded as the pinned engine's refusal, in [docs/restore-matrix.md](docs/restore-matrix.md) |
| mainnet | reachable only with `--accept-mainnet-risk` and its warning; sending on it is untested |

## Run it

```sh
python3 -m xzprv checks                 # what each acceptance check proves
python3 -m xzprv acceptance             # run the harness over every known engine
python3 -m xzprv acceptance --only-mock # synthetic engines only, no wallet needed
python3 -m xzprv address                # the wallet commands: address, receive, send, new,
                                        # export-seed, restore, set-password (see QUICKSTART.md)
python3 -m xzprv backup                 # seal and open a container to X25519 + ML-KEM-768
                                        # (needs the optional backup extra)
XZPRV_MONERO_BIN=/path/to/monero-x86_64-linux-gnu-v0.18.5.5 python3 -m xzprv live-ringct
                                        # the same check with RingCT on: hidden amounts
XZPRV_MONERO_BIN=/path/to/monero-x86_64-linux-gnu-v0.18.5.5 python3 -m xzprv live-subaddress
                                        # subaddresses: receive to a derived address, restore, compare
python3 -m xzprv exposure --receipt ADDR --view-key full
                                        # what an operation would disclose, before it happens
python3 -m xzprv support                # the Monero project's donation address, with a QR code
python3 -m xzprv ui                     # the test console (needs GTK 3 through PyGObject and a display)
make test                               # the whole suite, no wallet and no network needed; the release page carries the counts for its tag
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

Requires Python 3.11 or newer. The harness needs nothing else; the console needs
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
build can pay. The panel cannot pay it, so it shows the address and you pay from
your own wallet; sending is `xzprv send`, and it is tested on stagenet only. In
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
  cli.py             one entry point: checks, acceptance, the live checks, the
                     restore matrix, the wrong-offset demo, exposure, support,
                     scheme, backup, ui, and the wallet commands
  walletcli.py       the wallet commands: address, receive, send, new,
                     export-seed, restore, set-password
  walletd.py         run the wallet engine for one wallet file
  seedformats.py     what a seed phrase is, what it carries, and what it cannot
                     tell you
  seed.py            seed handling: show it once, export on purpose, restore
                     from it
  receive.py         the receive path: show an address, then notice a payment
                     arriving
  send.py            the send path: check everything that can be checked, then
                     let the engine sign
  networks.py        which Monero network a wallet talks to, and what each one
                     permits
  chainstate.py      a birth height is a chain fact only if a node said so
  qr.py              a QR encoder and PNG writer, standard library only
  support.py         the Support Monero panel: one verified address, display only
  models.py          integer-only atomic amounts, balances, history rows, snapshots
  fixtures.py        fixture loading and safety validation
  acceptance.py      the harness, its named checks and the check catalogue
  engines/
    base.py          the engine boundary: keys and signing live behind it
    mock.py          synthetic engine, always labelled as mock
    xmr_rpc.py       monero-wallet-rpc adapter: restore, scan, read, clean up
  exposure.py        disclosure warnings: address reuse, address export, view keys
  live/local_chain.py  the daemon, wallet and RPC mechanics both local chains
                       share
  live/xmr_testnet.py  throwaway local chain: mine, spend, read chain facts
  live/xmr_ringct.py   the same chain with RingCT on: hidden amounts
  live/xmr_subaddress.py  recovery of a wallet funded only through a subaddress
  live/xmr_matrix.py   the restore matrix: four kinds of seed, restored and then
                       checked against the chain
  live/xmr_demo.py     the wrong-offset demonstration, end to end, on a peerless
                       local stagenet chain
  ui/console.py      the console's decisions and text, no GTK: the seam the
                     suite tests
  ui/app.py          the console's GTK shell, drawing what console.py decides
docs/                architecture, acceptance plan, security model, threat model,
                     status, the restore matrix and the wrong-offset demo
tests/               the harness's own failure modes, the security boundaries, the
                     seed formats, the wallet commands and the engine adapters
```

## The rule this build is built around

A restore is not accepted because the same address appeared. It is accepted when
the recovered wallet returns the expected balance and the expected history,
including the change outputs from earlier spends. That rule came out of a
13 Dec 2026 finding in Cake Wallet: a restore that returned the expected address
still returned the wrong balance and history.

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

## Previous work

- **Kashif** — https://github.com/amrhamdy3/kashif-releases — a desktop wallet app. The installers and their SHA-256 digests are published in that repository; the source is private.
- **ictxmr** — https://github.com/amrhamdy3/ictxmr — a two-button Monero miner for normal computers: Python 3, standard library only, wrapping the real XMRig binary, MIT licensed.

## Licence

MIT. Copyright (c) 2026 Amr Hamdy, who owns the project and all rights in it.
See `LICENSE`.

## ملخص بالعربي

المشروع ده نسخة اختبار لمحفظة XZprv: بيقيس حاجة واحدة بدقة، هل استرداد المحفظة
بيرجّع نفس العنوان والرصيد والسجل اللي الشبكة بتقوله. استرداد XMR اتأكد بمحرك
Monero الرسمي على شبكة اختبار محلية معزولة، بما فيها عملية صرف حقيقية ومخرجات
الباقي. المحفظة بقت بتستقبل وتبعت XMR على stagenet، والإرسال اتأكد على شبكة
stagenet محلية بس: شبكة stagenet العامة والـ mainnet ما اتجربوش، والـ mainnet
محتاج `--accept-mainnet-risk` وبيترفض من غيره. المشروع بقى لمونيرو بس. مفيش
أموال حقيقية، ومفيش تدقيق أمني، والبايناريهات مش موقّعة. واسترداد polyseed
(16 كلمة) مش ممكن دلوقتي، لأن مفيش محرك صادر بيقرا عبارة 16 كلمة. الحدود
والتفاصيل في `docs/security-model.md`.

وفيه لوحة «Support Monero» في الـ CLI والكونسول بتعرض عنوان الصندوق العام
(General Fund) بتاع مشروع مونيرو مع كود QR وزر نسخ، والعنوان متأكد منه من
صفحتين رسميتين بتاريخ 15 ديسمبر 2026. دي للعرض بس: اللوحة نفسها مش بتبعت ولا
بتوقّع، فإنت اللي بتبعت من محفظتك بكلمة `xzprv send`، واللي اتجرب منها على
stagenet بس.
