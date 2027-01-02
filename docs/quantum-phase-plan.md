# The quantum phase: plan, stages, and what each one refuses to claim

A plan for the post-quantum track of this project, written 24 Dec 2026. It says
what "quantum-ready" can mean for a wallet that cannot make a chain post-quantum,
what each stage delivers, what each stage does not claim, and how the work is
arranged so a change of cryptographic direction costs the smallest part of it.

It has no dates. Monero's own research has none either, and a plan that invents
them would be the first thing to go stale.

## 0. The fact the whole plan is built on

Monero mainnet verifies Ed25519 and rejects a post-quantum signature. No wallet
can sign a post-quantum transaction today, and no wallet work changes that. So
"quantum-ready" here cannot mean "resists a quantum computer". It means:

> the parts of a wallet that do not need a consensus change are ready, tested and
> honest, and the parts that do need one are named, with the seam that takes them
> in built and proven.

Everything below follows from that sentence. Three things are in that first
group and only three: a backup sealed to a key that is not broken by Shor, a
restore that can be checked against the chain instead of against itself, and a
signature seam that refuses what mainnet does not verify.

## 1. What exists today, and what it is worth

| asset | state | what it is worth |
| --- | --- | --- |
| hybrid primitives (`xzprv-pq`) | X25519 with ML-KEM-768, Ed25519 with ML-DSA-65, spec, conformance vectors, mutation evidence, benchmarks | the measurements and the failure behaviour are reusable; the primitives are the most disposable thing in the project |
| sealed container, version 1 | shipped in this repository at v0.4.3, `docs/backup-format.md`; container version 2 and a second key-agreement suite landed in the tree on 26 December 2026, three days after that tag, so no release carries either of them, and the hybrid layer was hardened after v0.4.3 (an oversized file is refused before it is read, a key file's stored public half is checked against the one inside the secret key, and neither secret key type prints its halves in a `repr`) | real: a copy of a backup taken today does not open later against a machine that breaks X25519 alone |
| signature seam | shipped, `docs/signature-seam.md` | real: the refusal for a scheme mainnet does not verify is code, not a sentence |
| restore harness | proven on throwaway local chains, `docs/restore-matrix.md` | the actual differentiator: a restore is checked against chain facts, not against the wallet's report |
| restore claim (this phase's first milestone) | `docs/restore-claim.md`, twelve named checks, synthetic evidence | the link between the backup and the harness: a sealed backup that says what the wallet held, and a restore that is checked against it |

The honest competitive note, recorded on 18 Dec 2026: a sealed container is not a
differentiator, because Skylight Wallet 2.2.0 already advertises quantum-resistant
backups on FHSE. What is not commoditised is the restore check - a restored wallet
proving what it held and when, against the chain. That is why the milestones are
ordered the way they are, and why the primitives are not the centre of the plan.

## 2. The stages

### Stage 1 - a bound restore (this milestone)

**Deliverable.** A container carries an authenticated claim of what the wallet
held: its addresses, the receipts it knew about, the anchor height and that
block's hash. A check compares the claim, a restored wallet and a chain, and fails
at the check named for the thing that disagrees. Twelve checks, each with a
sentence saying what it proves.

**Showable.** `python3 -m xzprv backup restore-check` over a container, a restore
report and a chain record. `evidence/restore-claim-demo.json` records a pass and
four failures, each at its own check.

**Testable.** The claim's refusals, and one negative control per check -
a tampered container, another key, a wrong-offset restore, an address at the wrong
index, a receipt at another amount, a receipt that is not in the block at its
height, a chain that shows another hash, a restore scanned short of the anchor, a
claim that omits a funded address, a network mismatch.

**Does not claim.** A live node (the chain is a record), mainnet, an amount on a
mature chain, the sealing time, completeness of the wallet's history, or anything
post-quantum.

### Stage 2 - the same checks against a node

**Deliverable.** One adapter from `ChainFacts` to a daemon: a block's hash by
height and the transactions in it. The twelve checks run unchanged on a local
chain this build mined, so the claim is checked against a node instead of a
record.

**Showable.** A run on a throwaway local chain, with the claim sealed before the
run, and the negative controls repeated against it:
`scripts/restore_claim_live.py`, recorded in `evidence/restore-claim-live.json`
(five payment receipts on a local testnet chain this build mined, twelve of twelve
checks passing, five of five controls failing where they should; the wallet the claim
is made over only receives, so the claim's size does not depend on how fast the
machine mines). The command a
person runs is `backup restore-check --chain-daemon HOST:PORT`.

**Done, 25 December 2026.** `xzprv/chainfacts.py` is the adapter and
`backup restore-check --chain-daemon` is the way in. One finding worth keeping:
monerod answers a block's coinbase apart from its other transactions, so a block
reported without it makes every mined receipt look unanchored - the adapter puts
the two back together, and a test holds it.

**Testable.** The adapter's refusal paths - a daemon on another network, a height
it does not have, a block whose hash does not match - and the same negative
controls, now against real bytes.

**Does not claim.** Mainnet, a public network, a third-party verifier, or that a
receipt's amount is a chain fact on a chain where amounts are hidden.

**Also done, 2 January 2027.** The checks have now run on a chain that hides
amounts: a regtest chain at hard-fork version 16, where a second wallet pays the
first, so the claim holds a receipt whose amount only the wallet can decrypt
(`evidence/restore-claim-hidden.json`, 89 receipts, 87 visible and 2 decrypted,
twelve of twelve, six controls, 50.0 seconds). What that proves is narrower than it looks and the
record says so: the chain anchors the transaction and the block, not the amount, and
a decrypted amount raised by one piconero is caught by the restore and not by the
node. `docs/restore-claim.md` names the four defects the run exposed on the way.

### Stage 3 - a proof someone else can check

**Deliverable.** A detached restore attestation: the claim's digest, the anchor,
and a signature over both, published without the container. Someone holding the
public key can check what the wallet held at a block, without the secret key and
without the wallet file.

**Showable.** Two files: a private container and a public attestation; a verifier
that accepts the attestation against a chain and refuses a changed anchor.

**Testable.** A signature over the claim digest, refusal on a changed digest or
anchor, refusal under another key, and the same tests run over two schemes through
the existing seam so the caller does not change.

**Does not claim.** That the attestation proves the wallet's whole history, that
the signer is a person rather than a key, or that any signature scheme is chosen
on Monero.

**Done, 25 December 2026.** `xzprv/attestation.py` is the document and the
verifier, `backup attest-keygen`, `backup attest` and `backup verify-attestation`
are the way in, `docs/restore-attestation.md` is the write-up, and
`scripts/restore_attestation_demo.py` records ten cases in
`evidence/restore-attestation-demo.json` - three passes and seven failures, each at
the check named for it. Two corrections to this stage as planned:

- "the same tests over two schemes through the existing seam" cannot be done
  honestly today. The second scheme is a research identifier this build does not
  implement, and writing one to satisfy the test would pick a primitive the
  research has not picked. The seam is shown by signing and verifying through
  `xzprv.crypto.authorise`, and the tests hold the refusal of `ml-dsa-65`,
  `sphincs+` and an unknown name, each with the message `xzprv.crypto` gives.
  The identifiers are the registry's own: `sphincs+-sha2-128s`, the library's
  long name, is refused as an unknown scheme rather than as an unimplemented
  one, which is a different message and a different fact.
- A chain on another network is refused rather than used: the anchoring check
  fails with "nothing is compared across networks" instead of comparing a
  testnet claim against a mainnet record. That was not in the plan and is the
  obvious hole in it.

**Closed 26 December 2026.** The attestation had only ever been verified against a
recorded chain. `scripts/restore_claim_live.py` now signs an attestation of the
live claim and verifies it against the node that mined the chain, with two
controls: an anchor of another block, and a key the verifier was not told to
expect. Both fail where they should, and the native CI job runs the script.

### Stage 4 - the key agreement is a slot, not a choice

**Deliverable.** A second post-quantum KEM identifier behind the composite
encoding, so the hybrid half of the container is a slot: an isogeny-based
construction of the MIKE shape, or an NTRU-family KEM, plugs in as a new
algorithm identifier and a new format version, with containers written today still
opening.

**Showable.** Two containers, one per KEM identifier, opening under the same
reader, and a claim and a check that are byte-identical across them.

**Testable.** One conformance vector per identifier, the refusal of an unknown
identifier, and the unchanged claim and verifier tests as the proof that nothing
above the container moved.

**Does not claim.** That either scheme is safe, reviewed, or chosen. It claims
only that changing the choice is a small change.

**Done, 26 December 2026.** `xzprv/backup/kems.py` is the suite registry,
container version 2 carries the suite and its own component lengths, the key file
carries the suite, and `backup suites` lists what the build knows.
`scripts/suite_slot_demo.py` records `evidence/suite-slot.json`: two containers
over one claim, 2,967 bytes at version 1 and 7,370 bytes at version 2, the claim's
bytes and digest identical inside both (8fa744df...), the twelve restore checks
reporting the same result for both, and both cross-suite attempts refused by name.

Three things worth keeping from the work:

- Suite 2 is **HQC-128**, which is code-based, not lattice-based. A second
  lattice KEM would have left open whether the slot is a slot or an alias.
- Suite 1 keeps writing version 1, not version 2. A container sealed today still
  opens in the implementations that already read it, which is the whole point of
  "containers written today still open".
- The old key-file check that refused a secret key whose stored public half was
  not the one inside it had to move with the key: the suite registry now validates
  it, so a damaged key file is still refused as damaged rather than failing later
  as "wrong key". Two tests caught that when the slot was introduced.

### Stage 5 - knowing which protocol a receipt belongs to

**Deliverable.** A claim field naming the protocol generation a receipt belongs to
(classical RingCT, FCMP++/Carrot, Jamtis), and a check that refuses to compare
across generations. When Jamtis-383 or a post-quantum protocol lands, the claim
says which world a receipt came from, and a restore is checked inside that world.

**Does not claim.** Migration, a turnstile, or support for a protocol that does
not exist.

**Done, 26 December 2026.** Claim schema v2 carries `protocol` per receipt
(`ringct`, `fcmp++`, `jamtis`), and the receipt check refuses to compare across
generations instead of comparing two different objects. `evidence/protocol-generation.json`
records four cases: same generation passes and names the generation it compared
inside; across generations fails with both named; a restore that states no
generation passes with a note that it was not compared; and a version 1 claim
still checks exactly as before.

One decision worth keeping: the refusal went **inside** `outputs_recovered`
rather than into a thirteenth check. The twelve-check count is what the project's
docs and the campaign quote, and adding a check for a generation no chain has
activated would have inflated the number without adding a fact. The check's
sentence changed to say what it now refuses, which is the honest place for it.

## 3. The direction risk, and what it costs us

There is no binding decision on Monero's post-quantum primitives, and the live
direction has moved since the track started. Read on 24 Dec 2026 and again on 29
Dec 2026:

- research-lab **#167** (tevador, 5 Dec 2026) sketches a fully post-quantum
  protocol: FRI zk-STARKs, SPHINCS+ spend signatures proven inside the proof,
  and **X448 with MIKE** - an isogeny-based key exchange - for amounts and payment
  IDs. Its list of pros says "No lattices".
- research-lab **#171** (6 Dec 2026) argues the other way: against isogenies for
  the long term, for NTRU, and against Kyber specifically on patent grounds.
- research-lab **#172** (8 Dec 2026) proposes **Raccoon** rather than ML-DSA for
  spend authorisation, for its abort-free signer and multisig behaviour.
- The MRL discussion on #167 records tevador's answer to "I do not trust
  isogenies": "FWIW, I do not trust lattices." Neither side has won.
- The research moved on to a classical hedge: tevador's **Jamtis-383** spec
  (first version 15 Dec 2026, described as "basically completed" on 18 Dec and
  revised repeatedly since 15 December 2026,
  <https://gist.github.com/8fc1e47ef9bce264a614fad71e335801/revisions>)
  sits on new 383-bit curves, described as a hedge against a faster classical
  attack, not against a quantum computer. It specifies a migration sketch in
  Appendix D of that gist
  (<https://gist.github.com/8fc1e47ef9bce264a614fad71e335801#appendix-d-post-quantum-migration-protocol>)
  and does not carry a post-quantum key exchange: the appendix moves enotes to a
  future post-quantum enote format by a proof over a key preimage, and introduces
  no post-quantum KEM and no post-quantum signature. `docs/pq-roadmap.md` is this
  repository's record of the research, with the sources and the contested
  choices; this plan does not restate it.

Two conclusions, and they shape the plan:

1. **ML-KEM-768 is the least durable choice in the project**, and ML-DSA-65 more
   so: #172 proposes a different signature family outright, and the patent
   objection in #171 is aimed at Kyber by name. The plan therefore never lets a
   claim, a check or a format depend on either.
2. **The wallet-side work does not depend on which primitive wins.** A claim names
   a network, a height, a hash, addresses and receipts. A verifier compares three
   things. Neither contains a KEM or a signature. Whichever way Monero goes -
   MIKE, NTRU, Raccoon, SPHINCS+, Jamtis-383 - Stages 1, 2, 3 and 5 are unchanged,
   and Stage 4 is the only one that touches a primitive, behind an identifier.

What a change of direction would cost today: the ML-KEM-768 and ML-DSA-65 code,
their vectors and their benchmarks in `xzprv-pq`. That is deliberate. It is the
cheapest part to lose, it is already labelled a placeholder in that repository's
own README and spec, and nothing in this repository imports it.

## 4. What this phase will not claim, in any stage

- No claim of post-quantum transactions. Mainnet rejects them.
- No claim of audit or production readiness. No audit exists.
- No claim that a backup protects chain data that is already recorded. That
  exposure is retroactive and no wallet work reaches it.
- No claim that a primitive is the direction Monero will take, and no document
  that reads as if the direction were chosen.
- Nothing published that overstates what the code does. The standard is the
  README of `xzprv-pq`: what is measured, what is not, and what the tests cover.

## 5. If time is short, what to cut

In order, first to last:

1. **Stage 5.** It becomes useful only when a new protocol generation exists.
2. **Stage 4.** Valuable as insurance, but it buys nothing a person can see until
   a direction is chosen, and its cost is a second set of vectors and a format
   version.
3. **Stage 3.** A detached attestation is the most persuasive artifact of the
   three, but Stages 1 and 2 already give the owner the check; the attestation
   gives it to someone else. It is also where the signature scheme enters, which
   is the most contested primitive of all.

What must not be cut: **Stages 1 and 2**. A claim and a check that run against a
record prove the design; a check that runs against a node proves the product. If
only one thing is finished this phase, it is the check against a node, because
that is the sentence no other wallet can write.
