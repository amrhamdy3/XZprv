# The restore claim: a sealed backup that says what the wallet held

A sealed container protects a backup from being read. It says nothing about what
is inside it. This document is the other half: a container can carry an
authenticated statement of what the wallet held when it was sealed, and a restore
can be checked against that statement and against a chain, instead of against the
restored wallet's own report.

Status: experimental, synthetic, not audited. The checks run against a **recorded
chain** - a written-down set of a node's answers - and no node or Monero binary is
contacted by anything described here. Nothing here signs, spends, or talks to a
network. `docs/quantum-readiness.md` still governs what the project claims.

## 1. Why this exists

Two facts together:

- A hybrid-sealed backup is no longer a differentiator. Skylight Wallet 2.2.0
  advertises quantum-resistant backups built on FHSE. "Our backup is
  post-quantum" is a sentence another wallet already says.
- The restore harness in this repository already proves the thing that is harder
  to copy: a restored wallet is compared against values read from the chain, not
  against itself (`docs/restore-matrix.md`, `docs/status.md`). A wrong seed
  offset restores a valid, empty wallet and is caught because the addresses are
  compared first.

What was missing is the link between the two. A sealed backup that carries the
restore harness's expectations becomes a backup that can be *checked* after it is
opened: it says what the wallet held, at which block, and the check confirms that
statement against the chain and against the wallet that came back.

## 2. The claim

The claim travels inside the container's plaintext, in an envelope the same AEAD
seals, so any change to it is a container that does not authenticate:

```
magic "XZPRVCLM1" (9) | version 0x01 (1) | claim length (4) | claim, canonical JSON | payload
```

The claim's envelope does not change. `xzprv.backup.format` version 1 is what the shipped suite writes; version 2 exists for the second suite and carries the same claim, so nothing here depends on which of the two sealed the container. Version 1 of
the format `xzprv-pq/docs/vault.md` specifies, containers written by other
implementations still open, and a container with no envelope is reported as
carrying no claim rather than as carrying an empty one.

A claim names:

| field | meaning |
| --- | --- |
| `schema` | `xzprv-restore-claim-v1` |
| `network` | `mainnet`, `stagenet`, `testnet` or `regtest`; nothing is compared across networks |
| `software` | what wrote the claim, for a person reading it later |
| `anchor.height`, `anchor.hash` | the block the statement is about: a height and that block's hash |
| `sealed_at` | the time the sealer wrote down. **Informational only**: it is inside the AEAD, so it cannot be changed, and nothing proves it is true |
| `addresses[]` | `index`, `address`, and the receipts the wallet attributes to it |
| `addresses[].outputs[]` | `txid`, `index`, `height`, `amount_piconero`, `amount_source` |

`amount_source` is `visible-on-chain` or `wallet-decryption`, and it is not
decoration: on a young local chain the amounts are readable from the chain, and on
a mature chain they are encrypted to the wallet's keys and no daemon can read
them. Every amount says where it came from, and the report repeats it.

### Which protocol generation a receipt belongs to

A version 2 claim (`xzprv-restore-claim-v2`) adds one field to each receipt:
`protocol`, one of `ringct`, `fcmp++` or `jamtis`. A RingCT receipt and an FCMP++
receipt are not the same object - the second carries a proof the first does not -
so a claim that says which generation it came from can be checked inside that
generation instead of against whatever the restore happens to produce.

The refusal lives inside the receipt check rather than in a new check, and that is
deliberate: the project's public count is twelve checks, and a thirteenth for a
generation that no chain has activated would inflate the thing people quote
without adding a fact. `outputs_recovered` now says, in its own sentence, that a
claim and a restore naming different generations are refused rather than compared.
A restore report that states no generation is not assumed to be RingCT: the check
passes on the receipts and its detail says the generation was not compared.

A version 1 claim still parses, still encodes to the same bytes - which matters,
because an attestation signed the digest of those bytes - and still checks exactly
as before. A version 1 claim that carries a `protocol` field is refused: it is a
version 2 claim wearing a version 1 name, and the schema is what decides how the
bytes are read.

Naming a generation is not support for it. `fcmp++` and `jamtis` are named because
they are the generations this project expects to see; nothing here implements,
activates or understands either, and no check converts a receipt from one to
another.

A claim is refused when it contradicts itself: the same address, index or output
twice, a negative amount, an unknown network, a hash that is not 64 lower-case hex
characters, or **a receipt at a height above the anchor**. That last rule is the
one that keeps a claim honest about its own anchor: a receipt the anchor block
cannot contain is a claim written later than it says.

## 3. The check

`python3 -m xzprv backup restore-check --container C --key K --restored R --chain X`

It opens the container, reads the claim out of the authenticated plaintext, and
runs twelve named checks. Each one has a sentence saying what it proves, held in
`xzprv/restorecheck.py:CHECK_MEANINGS`, and the test suite fails if a check runs
without a sentence or a sentence outlives its check - the same rule the acceptance
harness holds.

| check | what it proves |
| --- | --- |
| `container_authenticates` | the bytes are the bytes that were sealed, under this key |
| `claim_present` | the container carries a claim; one that carries none is reported as such |
| `claim_well_formed` | the claim parses and does not contradict itself |
| `network_agrees` | claim, chain and restored wallet name the same network |
| `anchor_block_is_on_chain` | the chain shows a block at the claimed height |
| `anchor_hash_matches` | that block's hash is the one the claim names |
| `addresses_recovered` | the restored wallet derives every claimed address, at the claimed index |
| `outputs_recovered` | the restored wallet reports every claimed receipt, with the same transaction, height and amount |
| `receipts_are_anchored` | each claimed receipt's transaction is in the block the chain shows at the claimed height |
| `restored_balances_match_claim` | the restored balance behind each address is the claimed sum; it fails when the restore returned fewer addresses than the claim lists, so it cannot pass vacuously |
| `no_unclaimed_balance` | the restore reports no balance outside the claim, so a claim cannot quietly omit a funded address |
| `scan_reaches_anchor` | the restored wallet scanned at least to the anchor height |

A run passes only when all twelve pass. The first failure does not stop the
others: the report says every way the three disagree, because a person reading it
needs all of them.

## 4. What this proves, and what it does not

It proves:

- the container was sealed to this key by someone who held the wallet, and the
  statement inside it is the statement that was sealed;
- a wallet restored from those bytes derives the claimed addresses and reports
  the claimed receipts;
- each claimed receipt sits in a block the chain shows, at the height claimed,
  in a block whose hash is the one claimed.

It does not prove:

- **when the container was sealed.** A height and a hash prove which block the
  claim is about. A sealer can write a claim about block 75 tomorrow, and this
  check will pass. Timestamping it needs something outside this repository.
- **an amount on a mature chain.** Amounts there are encrypted to the wallet's
  keys. The chain check anchors the transaction and the block; it does not
  confirm a decrypted amount, and the report never calls one a chain fact.
- **that the wallet held nothing else.** Only the claim's addresses are checked.
  `no_unclaimed_balance` catches a restore that shows money the claim omits, and
  it cannot catch an address the restore does not derive either - the seed offset
  case is caught by `addresses_recovered`, not by completeness.
- **anything about mainnet or a public network.** The node in the live evidence
  is a throwaway local testnet node this build mined; a claim checked against a
  public node would still be a claim about a chain nobody's wallet depends on
  here, and nothing in this repository has run against mainnet.
- **anything post-quantum.** The claim and the check contain no primitive. They
  survive a change of direction; they do not deliver one.

## 5. Running it

```
python3 -m xzprv backup keygen --out backup.key --public-out backup.pub
python3 -m xzprv backup seal --to backup.pub --in wallet.json --out wallet.xzprv --claim claim.json
python3 -m xzprv backup open --key backup.key --in wallet.xzprv --out wallet.recovered.json --claim-out claim.out.json
python3 -m xzprv backup restore-check --container wallet.xzprv --key backup.key \
    --restored restored.json --chain chain.json
```

`restored.json` is what a restored wallet reports (network, scanned height,
addresses with balances and receipts). `chain.json` is what a node answered
(`{"network": ..., "blocks": {"75": {"hash": ..., "txids": [...]}}}`).

The container is read through the same guard `backup open` uses: a file larger
than the limit is refused from its directory entry, before anything reads it, so
`restore-check` is not a second way to make this process read a hostile file.

`scripts/restore_claim_demo.py --json-out evidence/restore-claim-demo.json` runs
the whole flow over a synthetic wallet and writes the evidence down: the agreeing
restore passes, and a tampered container, a wrong-offset restore, a claim that
hides a funded address and a container without a claim each fail at the check
named for them. The evidence file says in its own fields that it is synthetic,
that no funds exist and that no node was contacted.

## 6. The same checks against a node

`xzprv/chainfacts.py` is the adapter: it asks a `monerod` for a block's hash by
height and for the transactions in it, and nothing else. Four rules, each a
refusal rather than a guess: loopback by default (a node another machine runs can
answer anything, and the point of the check is that the answer does not come from
the wallet), the node's own `nettype` is the network the checks compare against, a
block that is not there is `None` while every other error is a refusal, and a
block's transactions include its **coinbase** - monerod answers the coinbase apart
from the other transactions, and a mined receipt is a coinbase output, so a block
reported without it would make every mined receipt look unanchored.

`python3 -m xzprv backup restore-check --container C --key K --restored R \
--chain-daemon 127.0.0.1:38081` runs the twelve checks against a node instead of
a record. `--allow-remote-daemon` is the
caller saying they trust another machine; without it a non-loopback address is
refused before anything is asked.

`scripts/restore_claim_live.py` is the run: a throwaway `monerod --testnet
--offline` and a `monero-wallet-rpc` beside it, from the pinned Monero v0.18.5.5
binaries; blocks mined to a throwaway wallet; a claim sealed over what that wallet
held, with the anchor height and its block hash read from the node; a restore of
the same wallet from its seed; the twelve checks against the node; then five
controls that must each fail at the check named for them.

The wallet the claim is made over only receives: the run mines to a wallet of its
own, then pays a second wallet a fixed number of times, and the claim is made over
that second wallet. The first version mined to the wallet it claimed, which made the
claim's size a property of the machine rather than of the script: the run asks the
daemon to stop mining, a fast machine lands hundreds of blocks before the stop takes
effect, and every one of them is a receipt. On one CI run that produced 421 outputs
and a claim of 66,886 bytes, past the format's 64 KiB bound; on another run the same
commit passed. The claimed wallet now holds exactly the five payments, so the claim
is 1,232 bytes whatever the miner did, and the evidence records how many outputs the
mining wallet held and were not claimed.

`evidence/restore-claim-live.json` is one run of it: five payment receipts, twelve of
twelve checks passing, five of five controls failing where they should, in 27.9
seconds. The CI job `native XMR proofs` runs the same script on the runner and
keeps the evidence as an artifact.

What that run adds to the record-based one: the chain facts come from a node, not
from a file, and the twelve checks did not change to get there. What it does not
add: mainnet, a public network, a third party's node, the sealing time, or an
amount the chain cannot show.

### A chain that hides the amount

The run above mines a chain on which every amount is in the clear, so every receipt
in its claim carries an amount the chain shows. `scripts/restore_claim_live.py
--chain ringct` asks the same twelve checks of a chain that hides amounts: a regtest
chain at hard-fork version 16, where a second wallet pays the first, so the claim
holds a payment whose amount is encrypted to the wallet's keys.

`evidence/restore-claim-hidden.json` is one run: 89 receipts, 87 carrying an amount
the chain shows and 2 carrying one the wallet decrypted (the payment, and the change
from funding the paying wallet), twelve of twelve checks passing, six of six controls
failing where they should, 50.0 seconds, and a claim of 15,352 bytes.

The control that matters is the sixth. A claim that raises a decrypted amount by one
piconero fails `outputs_recovered` and `restored_balances_match_claim`, and does
**not** fail `receipts_are_anchored`: the transaction is in the block at the height
the claim gives and the block is right, so the chain has nothing to compare. On a
chain that hides amounts the anchoring check proves where a receipt is, not what it
holds, and the comparison that catches a wrong amount is the restore, which decrypts
the output with the wallet's own keys. That is the limit of the idea, measured
rather than asserted.

Four things the run found, each invisible until a claim was made on a chain that
hides amounts, over a wallet that had spent:

- `monerod --regtest` reports its network as `fakechain`, and `xzprv.chainfacts`
  called that network `regtest`, so it refused every regtest chain: a claim sealed
  on one could never be checked against the node that made it. The adapter maps the
  two names now, and a test holds it.
- `get_address` takes the address indices as a list. A bare integer is accepted and
  ignored, which returns the primary address for every index; the claim's own
  self-consistency check is what refused the result, and the script asks correctly
  now.
- A claim built from the wallet's incoming transfer history is not a claim about what
  the wallet holds. It counts receipts the wallet has already spent, and it misses
  the change from a spend, which never appears as an incoming transfer. The receipts
  come from the wallet's own output list, filtered to unspent, and the run records
  how many spent receipts it left out: 11 here.
- `get_balance` answers an account total and a per-address row. Reading the total for
  a subaddress returns the same number for every address, which passes with one
  address and cannot pass with two.

What this run does not prove: anything about mainnet, a chain mature enough to carry
real history, or an amount on a chain where the receipt's transaction cannot be
found. The wallet RPC does not expose which `vout` position an output occupies, so a
receipt's `index` is the position among the wallet's own outputs in that transaction,
and the report says so in its own sentence rather than leaving it to be assumed.
