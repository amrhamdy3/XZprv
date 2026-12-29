# A wrong restore, caught: the demo, 18 Dec 2026

This document is one run of one command, written so that a stranger with the
Monero binaries can repeat it and see the same thing. It exists because the
failure it shows is the quiet one: a wallet restored without the seed offset it
was made with is a **different valid wallet**, with a zero balance and no
history. A tool that prints "restored, 0 XMR" has told the person their money is
gone.

The demonstration does this, in order, on a throwaway local stagenet chain:

1. creates a wallet from a fresh seed, and the same seed with a seed offset, so
   the two addresses can be compared;
2. funds the wallet that has the offset, so the chain holds something the wallet
   should own;
3. restores the same 25 words **without** the offset, which is the mistake a
   person makes when they forget a passphrase they once typed;
4. shows the tool catching it: it names both addresses, says they are two
   different wallets, says this one will never receive the payment, says to
   restore again with `--seed-offset`, and exits non-zero;
5. repeats the restore **with** the offset, and reads the balance back from the
   chain, so the instruction is shown to work instead of asserted.

## What you need

- The official Monero CLI release, Linux x64, **v0.18.5.5**. Its SHA256 is
  pinned in `docs/status.md` and in the command below.
- Python 3.11 or newer.
- Nothing else. The demo starts its own `monerod` with `--offline` and
  `--fixed-difficulty 1`, so it has no peers, no connection to a public network,
  and no funds.

## The commands, in order

Run these from the repository root, where `python3 -m xzprv` finds the package.

```bash
curl -fsSLo monero.tar.bz2 https://downloads.getmonero.org/cli/monero-linux-x64-v0.18.5.5.tar.bz2
echo "143522112e46ff2a878e96986302da732fa51a34411e4a3a75e75c3775f82978  monero.tar.bz2" | sha256sum -c -
tar xjf monero.tar.bz2
XZPRV_MONERO_BIN="$PWD/monero-x86_64-linux-gnu-v0.18.5.5" python3 -m xzprv demo-wrong-offset
```

The hash check prints `monero.tar.bz2: OK`. The demo takes about 45 seconds. It
prints the following, in this order, and exits 0 when every step behaved the way
this document says it does.

Two kinds of value in the transcript are this run's own, and are written here as
placeholders so the document is the same on every machine:

- `<plain>` is the address the 25 words derive with no offset. It is also the
  address the restore in step 3 derives, which is the whole point.
- `<paid>` is the address the same 25 words derive with the offset, and the
  address the payment went to.
- `<txid>` is the payment transaction, `<workdir>` the run's temporary
  directory, `<monero-bin>` the directory you unpacked the release into, and
  `<port>` the loopback port the demo picked.

<!-- demo-transcript:begin -->
```text
xzprv demo-wrong-offset
network stagenet, peerless: the daemon runs with --offline and --fixed-difficulty 1
monero monerod 0.18.5.5-release, monero-wallet-rpc 0.18.5.5-release

step 1  create a wallet with a seed offset
  the same 25 words, no offset        <plain>
  the same 25 words, with the offset  <paid>
  one phrase, two different addresses: the offset is not in the 25 words

step 2  fund the wallet the chain will pay
  the payer mined 75 blocks to itself
  the payer paid 3 XMR to <paid> in <txid>
  the payer mined 10 more blocks, so the payment is spendable
  that wallet holds 3 XMR, spendable 3 XMR

step 3  restore the same 25 words without the offset: the mistake
  the 25 words are the same; the offset was left out
  python3 -m xzprv restore --network stagenet --monero-bin <monero-bin> --daemon-address 127.0.0.1:<port> --wallet-dir <workdir>/wallet --wallet demo-wrong --height 0 --no-password --seed-file <workdir>/demo-seed.txt --expect-address <paid>

step 4  the tool refuses to call it a success
  the tool printed, and exited 1:

the restored wallet derives <plain>
the address you expected is <paid>
those are two different wallets: this one holds 0 piconero and will never receive the payment
restore again with --seed-offset and the passphrase this wallet was made with

  exit code 1

step 5  the same restore with the offset returns the wallet the chain paid
  python3 -m xzprv restore --network stagenet --monero-bin <monero-bin> --daemon-address 127.0.0.1:<port> --wallet-dir <workdir>/wallet --wallet demo-right --height 0 --no-password --seed-file <workdir>/demo-seed.txt --expect-address <paid> --seed-offset demo-offset-not-a-secret
  address <paid>
  balance 3000000000000 piconero (3 XMR), spendable 3000000000000 piconero
  exit code 0
  the same wallet file, opened in the engine and read back from the chain

the chain is gone: the data directory, every wallet file and the seed file were deleted
```
<!-- demo-transcript:end -->

## Step by step

**Step 1, a wallet with a seed offset.** The official engine makes a wallet from
a seed it generates in this run, then the same 25 words are restored with a seed
offset. The two addresses differ. What to conclude: an offset is seed material.
It is not in the 25 words, and nothing in the phrase says whether one was used.
It is a mask on the key, not a cipher on the phrase: Monero subtracts a
CryptoNight hash of the offset from the spend key, so the words are untouched
and no wrong offset can be told from a right one by looking at them
(`docs/restore-matrix.md` carries the source line).
The offset here is the published constant `demo-offset-not-a-secret`, written in
`xzprv/live/xmr_demo.py`; the seed it is applied to exists only inside one run.

**Step 2, funding.** A second wallet mines 75 blocks on the same local chain and
pays 3 XMR to `<paid>`, then mines 10 more so the payment is spendable. The
amount and the transaction id are read back from the daemon and from the funded
wallet's own history, not from the tool under test. What to conclude: the chain
really holds a payment to the wallet that has the offset.

**Step 3, the mistake.** The same 25 words are restored through this build's
`restore` command, with the offset left out, and with `--expect-address <paid>`:
the address the payment went to, which is the one thing a person actually has
(the payment record, a withdrawal, a saved address). The tool is never told the
offset. What to conclude: this is an ordinary restore, run by the product's own
code path, against the same local node.

**Step 4, the catch.** The tool prints four lines and exits 1. It does not print
its "restored ..." block, and it does not print a zero balance as a success.
What to conclude: a restore that derives a wallet nobody meant is reported as a
failure that names both wallets, in the tool's own words, at the moment it
happens. The first line names the wallet the restore derived, which is the plain
wallet, `<plain>`. The second names the wallet the payment went to. The third
says the payment will never arrive. The fourth says how to fix it.

**Step 5, the fix.** The same restore with `--seed-offset` returns `<paid>`, and
the wallet file it wrote is then opened in the engine and read back from the
chain: the same address, 3 XMR, and the payment transaction in its history. What
to conclude: the instruction in the fourth line is not a guess; it is the restore
that works.

## The four lines, on their own

This is what the tool printed at step 4, with the addresses of that run:

```text
the restored wallet derives 53SfimrXbhNXSN3VdR1D4cWouQEkmxWJAhCYhtHvtwrK591sxVErd1cWDvwQGevT8JbSGvsvPVHaGgK3oU3w36Us6JRD6ha
the address you expected is 59SqCRSjaF8Y5maCCd71uri3PTBN5hnEYNvSdmnpLED587Q3FCFvHoS1ituHmbCKDnPhRpgY2QCBzRsEDEV6zXXCE8mwfZX
those are two different wallets: this one holds 0 piconero and will never receive the payment
restore again with --seed-offset and the passphrase this wallet was made with
```

They are printed to stdout, in that order, and the command's exit code is 1, so a
script or a person reading the output cannot mistake the restore for a success.

## What this does not prove

- **It is not mainnet.** The chain is a throwaway stagenet node with no peers,
  and every wallet file it makes is deleted at the end of the run.
- **It does not make a person remember their offset.** It makes forgetting it
  loud instead of silent, and only when they name an address the wallet should
  have. Without `--expect-address` the tool prints the general warning it always
  printed ("no seed offset was given ... restore again with `--seed-offset`"),
  because nothing else in the seed can tell it which wallet was meant.
- **It says nothing about seeds it cannot read.** A polyseed, a wrong word, a
  wrong restore height: those have their own refusals, and the restore matrix in
  `docs/restore-matrix.md` is where they are recorded.

## Why this document cannot quietly rot

`tests/test_demo_wrong_offset.py` reads the transcript block above and the
`evidence/wrong-offset-demo.json` captured run, and fails if either stops
matching what `xzprv demo-wrong-offset` prints. With `XZPRV_MONERO_BIN` set it
runs the whole demonstration again and compares the new transcript, line for
line, to this document; without the binaries it still compares the document to
the captured run, so a change to the four lines fails offline. The native job in
`.github/workflows/ci.yml` runs the live half on every push.

The captured run is `evidence/wrong-offset-demo.json`: the same transcript, each
step's facts read from the daemon, the tool's own stdout and exit code at step 4,
and the seed and offset named only as fingerprints. The run that produced it took 43.7 seconds,
mined 86 blocks and left nothing behind.
