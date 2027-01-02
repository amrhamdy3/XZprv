<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://xzprv.pages.dev/brand/xzprv-wordmark-reverse.svg">
    <img src="https://xzprv.pages.dev/brand/xzprv-wordmark.svg" alt="XZprv" width="420">
  </picture>
</p>

# XZprv

XZprv is a Monero wallet-engine project: a Python application layer with a
native wallet engine behind it. Its current work is **restore verification** -
proving that a wallet restore returns what the chain actually says it should,
rather than what the restored wallet says about itself. A second track,
**quantum readiness**, runs alongside it: the parts of a wallet that need no
consensus change made ready and tested, and the parts that do need one named,
with the seam that takes them in built.

Monero is the whole of its scope. This repository is a test prototype: a wallet
you can be paid with and pay from on stagenet, holding no funds of its own.
Nothing here has been audited, the desktop binaries are unsigned, and it is not
a wallet to keep money in.

Project page: <https://xzprv.pages.dev/>

Read [docs/security-model.md](docs/security-model.md) before anything else: it
states what is proven, what is not, and the boundaries the code keeps.
[docs/scope-and-roadmap.md](docs/scope-and-roadmap.md) records what this project
is and is not trying to become, and what was considered and dropped.
The white paper is [docs/whitepaper.md](docs/whitepaper.md), with its Arabic
translation at [docs/whitepaper.ar.md](docs/whitepaper.ar.md): what the project
is, what it proves and what it does not, an evidence index, and the measurement
behind its numbers.

## The two tracks

### Restore verification

The rule the track is built on: a restore is not accepted because the same
address appeared. It is accepted when the recovered wallet returns the expected
balance and the expected history, including the change outputs from earlier
spends. The rule came out of a 15 Oct 2026 finding in Cake Wallet
([cake_wallet#3722](https://github.com/cake-tech/cake_wallet/issues/3722), open
since then): a passphrase that is not NFKD-normalised derives a different
wallet from the same words, so a restore that looks complete still returns the
wrong balance and history. Every expected value in the live checks comes from
the chain - coinbase outputs read through the daemon, the spend transaction's
fee and its change, the 60-block lock rule - and never from the wallet under
test.

What the track has produced, each checkable in this tree:

| produced | where it is |
| --- | --- |
| **The restore matrix.** Four kinds of Monero seed - legacy 25-word, seed offset, passphrase, polyseed 16-word. 18 named checks are defined; 14 ran in the recorded capture, where three cells were restored and checked against the chain and the polyseed cell is recorded as the pinned engine's refusal, proven on a private chain by a build of monero master. | [docs/restore-matrix.md](docs/restore-matrix.md), `evidence/restore-matrix.json`, `xzprv/live/xmr_matrix.py` |
| **The conformance checks.** Twelve named checks comparing a sealed claim, a restored wallet and a chain, each failing at the check named for the thing that disagrees. Run against a node as well as a recorded chain: twelve of twelve, with five negative controls failing where they should. | [docs/restore-claim.md](docs/restore-claim.md), `xzprv/restorecheck.py`, `evidence/restore-claim-live.json` |
| **The signed restore attestation.** The claim, signed, published without the container, checkable by someone who holds the public key and a node. Nine named checks; Ed25519 is the only scheme it implements. | [docs/restore-attestation.md](docs/restore-attestation.md), `xzprv/attestation.py`, `evidence/restore-attestation-demo.json` |
| **The native XMR recovery proof.** A wallet mined, spent from and restored from its seed against the official Monero engine, with the balance and every history row reproduced from chain arithmetic. | `python3 -m xzprv live-xmr`, run by CI on every push |

### Quantum readiness

The fact the track is built on: Monero mainnet authorises a spend with ring
signatures built on Ed25519 and rejects a transaction carrying a post-quantum
signature, so no wallet can sign a post-quantum transaction today. This project
claims none. "Quantum-ready" here means that the parts of a wallet that do not
need a consensus change are ready, tested and honest, and the parts that do need
one are named, with the seam built and proven. The plan is
[docs/quantum-phase-plan.md](docs/quantum-phase-plan.md): five stages, no dates,
and a section on what each stage refuses to claim.

| produced | where it is |
| --- | --- |
| **A sealed backup whose key agreement is a suite slot.** Suite 1 is X25519 with ML-KEM-768 at container version 1, and that is what ships. Suite 2 is X25519 with HQC-128 at version 2 - code-based, not lattice-based - carried to prove the slot is a slot: the claim inside the container is byte-identical whichever suite sealed it, and the twelve checks report the same result for both. A container opens only if both halves of its own suite are broken. | `python3 -m xzprv backup`, [docs/backup-format.md](docs/backup-format.md), `xzprv/backup/kems.py`, `evidence/suite-slot.json` |
| **A claim schema that names its protocol generation.** A version 2 claim carries `protocol` on every receipt (`ringct`, `fcmp++`, `jamtis`), and the receipt check refuses to compare across generations instead of comparing two different objects. A version 1 claim still parses and encodes to the same bytes, so an attestation signed over one still verifies. | [docs/restore-claim.md](docs/restore-claim.md), `xzprv/backup/claim.py`, `evidence/protocol-generation.json` |
| **A signature seam.** `xzprv/crypto` is a registry of signing schemes: Ed25519 is the one it accepts, the post-quantum names are registered and refused with the reason, and the attestation signs through the seam rather than around it. | [docs/signature-seam.md](docs/signature-seam.md), `xzprv/crypto/`, `tests/test_crypto_seam.py` |
| **The research record.** Which Monero proposals the track follows, which choices are contested, and why ML-KEM-768 is treated as the least durable choice in the project. | [docs/pq-roadmap.md](docs/pq-roadmap.md), [docs/quantum-readiness.md](docs/quantum-readiness.md) |

The primitives prototype - X25519 with ML-KEM-768 for key agreement and Ed25519
with ML-DSA-65 for signatures, with its specification, its benchmark and trial
demo binaries for Linux, Windows and macOS (v0.1.0-demo.3) - is a separate
public, MIT-licensed repository: <https://github.com/amrhamdy3/xzprv-pq>. It is a
research prototype: not a wallet, not a security claim, and not audited.

**This wallet does not import it and does not depend on it.** Nothing in this
repository needs it to build, install or run, and no claim on this page rests on
it. It holds no wallet keys, reads no wallet file and cannot spend: it exists to
show, with tests and numbers, what a post-quantum path would cost and where it
would sit in a wallet that is not post-quantum today. What this build ships is
its own sealed-container code, `xzprv/backup`, behind the optional `backup`
extra.

## How to check the strongest claim yourself

The strongest claim here is native XMR recovery: a wallet mined, spent from, and
restored from its seed, with the balance reproduced from chain arithmetic. That
run needs the official Monero binaries, so CI does it on every push instead of
asking you to trust a number in a document. The job
`native XMR proofs (Monero binaries)` downloads Monero v0.18.5.5 from
downloads.getmonero.org, verifies binaryFate's signing key and the GPG signature
on getmonero's signed hash list, cross-checks the current release binary against
that list, then runs `live-xmr`, `live-ringct`, `live-subaddress` and
`demo-wrong-offset` on the runner, and then the live restore-claim script, which
runs the twelve conformance checks and verifies the attestation against the node
that run mined. The transcript is kept as the `native-xmr-transcript` artifact of
the run and the verdict is on its summary. Green run on `main`:
<https://github.com/amrhamdy3/XZprv/actions/runs/51966829136>.

You can run the same check on your own machine. It starts
`monerod --testnet --offline` on random loopback ports, mines a throwaway
wallet, spends from it to a second throwaway wallet, then asks the official
`monero-wallet-rpc` to restore the first wallet from its seed and compares the
result against values read from the chain:

```sh
XZPRV_MONERO_BIN=/path/to/monero-x86_64-linux-gnu-v0.18.5.5 python3 -m xzprv live-xmr
```

The cheaper checks, which need no Monero binaries: `python3 -m xzprv acceptance`
runs the harness over every engine on the machine, and `python3 -m xzprv checks`
prints the 19 named checks with a one-line meaning each. A mock pass exercises
the harness, the models and the reporting path; it is not evidence that XMR
recovery works.

## The quiet failure it catches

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

## What this is not

- **Not a post-quantum wallet.** No post-quantum scheme is chosen, implemented
  for a chain, or reviewed here. Mainnet rejects a post-quantum signature, so
  nothing in this repository makes a transaction post-quantum. A sealed backup
  and a claim schema are wallet-side work; they are not a change to the chain,
  and they do not reach chain data that is already recorded.
- **The sealed backup is not audited.** Nobody outside has reviewed the format.
  It seals files, not the wallet, and it needs the optional `backup` extra.
- **The KEM suites are a slot, not a choice.** Suite 2 is carried to prove a
  different family plugs in; it is not chosen, not reviewed here, and not
  recommended.
- **Nothing here is audited or production ready.** What exists is a tagged test
  release, v0.4.4.
- **Mainnet sending is refused** without `--accept-mainnet-risk` and its warning,
  and it is untested even then. Stagenet is the default, and the public stagenet
  network has not been used either.
- **The desktop binaries are unsigned.** macOS Gatekeeper and Windows SmartScreen
  may warn on first run.
- **The desktop app has not run on a phone.** The Android build (tag
  `android-v0.1.1`) has not been run on a phone or an emulator, and this desktop
  release carries no mobile bridge.
- **A native pass is evidence for the case it ran, and nothing wider.** On the
  testnet run the amounts are visible because the chain is young, and change is
  verified through the balance because the engine does not report change as a
  history row. On the regtest run RingCT is active, so the amounts are hidden and
  the change is proven by spending it after a restore. A mature public chain is
  untested.
- **No released engine restores a polyseed.** The matrix records the pinned
  engine's refusal as a proven behaviour; the restore itself is proven only on a
  private chain by a build of monero master.
- **An attestation does not prove who the key belongs to**, when the container
  was sealed, or that the wallet held nothing else. It proves a key signed those
  bytes, and that the chain shows the block and the transactions it names.
- **No support promise and no compatibility promise.** The licence is MIT.

## Where the scope document is

[docs/scope-and-roadmap.md](docs/scope-and-roadmap.md) is the decision record:
what XZprv is today, which parts of the bigger plan already exist and where,
what was considered and dropped, and the one fact that governs the rest - that
mainnet authorises spends with Ed25519 ring signatures and rejects a
post-quantum one. Alongside it,
[docs/security-model.md](docs/security-model.md) states what is proven and the
boundaries the code keeps, and [docs/status.md](docs/status.md) separates what
was exercised from what is planned, dated.

## Quickstart

`QUICKSTART.md` takes a stranger from a clean Linux box to a passing acceptance
run in five commands, with the optional steps marked. It is verified from a
fresh clone and an empty virtualenv before it is published.

## Releases

**v0.4.4 is the current release**:
<https://github.com/amrhamdy3/XZprv/releases/tag/v0.4.4>. It carries everything
this page describes on the two tracks - the claim and its twelve checks, the
check against a node, the attestation, the suite slot, the protocol-generation
field and the polyseed matrix cell - all of which landed on `main` after v0.4.3,
and it fixes what the 2 January audit found in the desktop build, the release
gate, the sealed container and the CLI's refusals. Its desktop binaries are the
first that can run `restore-matrix`: the one-file build carries `xzprv/data`, and
the release gate runs the command and requires its refusal. The release includes
four desktop archives, a Python wheel, a source distribution and
`SHA256SUMS.txt`. Each desktop executable is run on its target OS by the release
workflow before its archive is published.

The suite at `bf182a6` runs 820 tests with the backup extra installed: 773 pass
and 47 skip, 45 of them needing the official Monero binaries and 2 needing GTK and a
display. Measured with `make test` on a clean checkout of that commit, Python
3.11.18. A skip is a test this machine could not run, not a test that passed.
The count moves as tests are added, so it is anchored to a commit rather than
kept current: CI reports the current figure on every push, and
[docs/status.md](docs/status.md) carries the line its own script writes from a
run.

From 0.3.0 on, each desktop archive carries the `xzprv` executable and a short
`README.txt`, and nothing else. Run the binary without arguments for its build
version, engine availability and offline acceptance checks.

v0.1.0 was the first tag, with 135 tests; v0.2.0 packaged the quickstart, v0.2.1
put the fixtures inside the wheel, v0.2.2 added the prebuilt binaries, v0.2.3
switched to per-platform archives, and v0.2.4 and v0.2.5 added further
command-line and Windows packaging work. v0.3.0 brought the post-quantum work
into the repository: the sealed backup and the signature-scheme seam. v0.3.1
fixed the console and made its CI job fail when the console tests skip; v0.4.0
added receive and send on stagenet. It is a test-only prototype; the release does
not change that.

## What works today

| area | state |
| --- | --- |
| recovery acceptance harness | working, 19 named checks, each with a stated meaning (`xzprv checks`) |
| native XMR recovery | **proven** on a throwaway local testnet chain: address, balance, split and every history row, including a real spend |
| restore matrix | working: four kinds of seed, three of them restored and checked against the chain, the fourth recorded as the pinned engine's refusal, in [docs/restore-matrix.md](docs/restore-matrix.md) |
| restore claim and its conformance checks | working: twelve named checks over a claim, a restore and a chain, each with a stated meaning; run against a recorded chain and against a node, in [docs/restore-claim.md](docs/restore-claim.md) |
| signed restore attestation | working: nine named checks, Ed25519 only, verified against a node that mined the chain, in [docs/restore-attestation.md](docs/restore-attestation.md) |
| sealed backup | experimental, not audited: `python3 -m xzprv backup seal` seals a file to a key agreement that is a suite slot, not a fixed scheme. Suite 1 is X25519 with ML-KEM-768 in container version 1, and that is what ships. Suite 2 is X25519 with HQC-128 in version 2, carried to prove the slot is a slot rather than because HQC was chosen. A container opens only if both halves of its own suite are broken. It needs the optional `backup` extra, and it seals files, not the wallet |
| protocol generation in a claim | working: claim schema v2 names the generation a receipt belongs to (`ringct`, `fcmp++`, `jamtis`) and the check refuses to compare across generations; a version 1 claim is unchanged in bytes and meaning |
| seed formats | reads a legacy 25-word phrase, a 16-word polyseed and a passphrase-encrypted seed; restoring a polyseed is not possible with any released engine, because none reads a 16-word phrase. A build of monero master restores one on a private chain, in [docs/restore-matrix.md](docs/restore-matrix.md) |
| graphical console | working (GTK 3), clearly marked test-only |
| Support Monero panel | working, display only: the Monero project's General Fund address, a QR code and a copy button. The panel cannot pay the address, and it holds no key |
| signing, broadcasting | working: `xzprv send` builds, signs and relays inside the engine, on stagenet by default |
| sending, proven | **stagenet only**: a real payment in and a real payment out on a throwaway local stagenet chain, 22 named checks in `evidence/stagenet-send.json` |
| mainnet | reachable only with `--accept-mainnet-risk` and its warning; sending on it is untested |

## Run it

```sh
python3 -m xzprv checks                 # what each acceptance check proves
python3 -m xzprv acceptance             # run the harness over every known engine
python3 -m xzprv acceptance --only-mock # synthetic engines only, no wallet needed
python3 -m xzprv address                # the wallet commands: address, receive, send, new,
                                        # export-seed, restore, set-password (see QUICKSTART.md)
python3 -m xzprv backup --help          # the container commands: keygen, pubkey, seal,
                                        # describe and open (needs the optional backup extra)
python3 -m xzprv backup restore-check --container C --key K --restored R --chain X
                                        # the twelve conformance checks, over a recorded chain
python3 -m xzprv backup verify-attestation --attestation A --public-key P --chain-daemon 127.0.0.1:38081
                                        # the nine attestation checks, against a node
XZPRV_MONERO_BIN=/path/to/monero-x86_64-linux-gnu-v0.18.5.5 python3 -m xzprv live-ringct
                                        # the same check with RingCT on: hidden amounts
XZPRV_MONERO_BIN=/path/to/monero-x86_64-linux-gnu-v0.18.5.5 python3 -m xzprv live-subaddress
                                        # subaddresses: receive to a derived address, restore, compare
XZPRV_MONERO_BIN=/path/to/monero-x86_64-linux-gnu-v0.18.5.5 python3 -m xzprv restore-matrix
                                        # four kinds of seed, each checked against a chain
python3 -m xzprv exposure --receipt ADDR --view-key full
                                        # what an operation would disclose, before it happens
python3 -m xzprv scheme                 # the signature scheme mainnet accepts, and why the rest are refused
python3 -m xzprv support                # the Monero project's donation address, with a QR code
python3 -m xzprv ui                     # the test console (needs GTK 3 through PyGObject and a display)
make test                               # the whole suite, no wallet and no network needed
```

On a headless machine the console exits 2 rather than with a GTK traceback, and
prints three lines: the error it hit, that the console needs GTK 3 and a display
(run it on a desktop session or under Xvfb), and the pointer to `make capture-ui`.
Where GTK 3 is not installed at all, the first line is the PyGObject import error
with the apt command that fixes it. To photograph it from the X server
(Xvfb + `xwd` + Pillow):

```sh
make capture-ui                          # every state it can reach
XZPRV_MONERO_BIN=... python3 -m xzprv ui --auto --only-live   # just the live state
```

Requires Python 3.11 or newer. The harness needs nothing else; the console needs
GTK 3 through PyGObject, and the sealed backup needs the `backup` extra.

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
  chainfacts.py      block hash by height, and the transactions in it, from a
                     node: what the claim checks are anchored to
  qr.py              a QR encoder and PNG writer, standard library only
  support.py         the Support Monero panel: one verified address, display only
  models.py          integer-only atomic amounts, balances, history rows, snapshots
  fixtures.py        fixture loading and safety validation
  acceptance.py      the harness, its named checks and the check catalogue
  restorecheck.py    the twelve conformance checks over a claim, a restore and a
                     chain
  attestation.py     the signed restore attestation: the document, the signer
                     through the scheme seam, and the verifier
  backup/
    claim.py         the restore claim, version 1 and version 2, and its refusals
    kems.py          the suite registry: which key agreement a container carries
    container.py     sealing, opening, and the guards around both
    keys.py          key files, and the checks a key file is held to
    format.py        the container layout, version by version
    hybrid.py        the composite key agreement and its encoding
  crypto/            the signing-scheme registry: Ed25519 accepted, the
                     post-quantum names registered and refused with the reason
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
                     status, the restore matrix, the claim, the attestation, the
                     quantum plan and roadmap, and the wrong-offset demo
tests/               the harness's own failure modes, the security boundaries, the
                     seed formats, the wallet commands, the engine adapters, the
                     claim and the attestation
```

## Previous work

- **Kashif** - https://github.com/amrhamdy3/kashif-releases - a desktop wallet app. The installers and their SHA-256 digests are published in that repository; the source is private.
- **ictxmr** - https://github.com/amrhamdy3/ictxmr - a two-button Monero miner for normal computers: Python 3, standard library only, wrapping the real XMRig binary, MIT licensed.

## Ownership and licence

XZprv is Amr Hamdy's project. All rights in this repository and in the software
it contains are his, and it is released under the MIT licence. Copyright (c)
2026 Amr Hamdy. See `LICENSE`; every source file the project owns carries the
same two-line header.
