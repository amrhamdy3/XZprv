# The post-quantum roadmap, and what a wallet can do at each stage

This document maps the stages Monero's research describes to what a wallet can
actually build, and says plainly which parts are out of a wallet's reach. It has
no dates and no milestones of its own: everything about Monero's plans below is
attributed to the source it came from, and the source sets no date for any of
the work it describes.

Sources read for this document on 29 December 2026:

- `monero-project/research-lab` issue 167, "Fully post-quantum Monero", opened by
  tevador on 5 December 2026, last updated 9 December 2026: the three-stage
  roadmap, the protocol sketch and its stated costs.
- `monero-project/research-lab` issue 171, "Key Exchange Mechanism for a
  Post-Quantum Protocol" (kayabaNerve, 6 December 2026, last updated 26 December
  2026): an argument against the isogeny key exchange and for a per-output
  key-encapsulation blob.
- `monero-project/research-lab` issue 172, "Raccoon as Monero's Post-Quantum
  Spend-Authorization Signature" (kayabaNerve, 8 December 2026): Raccoon in
  place of ML-DSA or SPHINCS+.
- Jamtis-383, tevador's gist `8fc1e47ef9bce264a614fad71e335801`, first version
  15 December 2026 and revised several times since, most recently on 29 December
  2026: the addressing protocol, on 383-bit elliptic curves, with a migration
  sketch in Appendix D.

None of these is a decision. Issues 167, 171 and 172 are proposals and arguments
in an open research thread, and Jamtis-383 is a draft gist, not a specification
the network has adopted. Where they disagree, this document says so rather than
picking a winner.

## 1. What mainnet verifies today

Monero mainnet authorises a spend with Ed25519. The spend keys are Ed25519 keys
and the ring signatures (MLSAG, CLSAG) are built on that curve
(`monero-project/monero`, `src/crypto`). A transaction carrying a post-quantum
signature is not a valid Monero transaction: the network rejects it.

So nothing in this repository signs a post-quantum transaction, and nothing here
can. `xzprv/crypto/__init__.py` makes that a refusal in code rather than a sentence in a
README: a scheme that mainnet does not verify cannot be used, and the refusal
names the consequence and the source.

## 2. The stages, as the research states them

Issue 167 describes the current roadmap as roughly three steps:

1. **FCMP++ and Carrot**, which the issue calls fully classical protocols, with
   some improvements to forward secrecy.
2. **Jamtis**, later, described as a FCMP++-compatible addressing protocol with
   post-quantum privacy.
3. **A fully post-quantum protocol**, later still, covering post-quantum privacy
   and soundness, with migration through what the issue calls a post-quantum
   turnstile.

The issue then sketches what such a protocol would look like. The sketch is a
sketch: the issue presents it as a shape, not a schedule, and nothing in it is
promised for a version or a date.

What the sketch contains, in the issue's own terms: a FRI-based zk-STARK with
recursion over a Poseidon hash on the KoalaBear field (or Blake2s); SPHINCS+
spend-authorisation signatures that are proven inside the transaction's STARK
proof and never appear on chain; a public key that is a hash commitment, with
spending proven as knowledge of the preimage; X448 together with MIKE (an
isogeny-based key exchange) for encrypting amounts and payment IDs; an address
that is a 183-byte tuple encoded as roughly 250 to 300 characters; one zk-STARK
proof per transaction of a few hundred KB; and recursive aggregation of
transaction proofs so a new node verifies one proof for history and the rest from
the aggregation height.

The issue also states its own costs: post-quantum privacy rests on a relatively
recent isogeny-based key exchange, hybridised with ECDH; unlinkable subaddresses
are not possible, and addresses carry an encrypted payment ID instead;
transaction sizes on the peer-to-peer layer are hundreds of KB; and wallet
scanning costs about 5 ms per on-chain transaction.

### 2a. Jamtis now has a draft, and it is classical

After issue 167 was written, Jamtis acquired a draft: Jamtis-383, tevador's gist,
first version 15 December 2026 and revised several times since. Two things about
it matter for a roadmap that is supposed to be post-quantum.

The first is that the keys are elliptic curves. As the draft tells it, an NSA
advisory in December 2026 recommending an immediate move to post-quantum
cryptography, and rumors of a possible new attack on elliptic curves, led Monero
to plan a migration from its 255-bit curve to 383-bit ones: M-383 for
Diffie-Hellman and Helios-383 for everything else, rolled out with FCMP++.
Jamtis-383 is built on that change. It is an addressing protocol, not a
post-quantum one.

The second is what privacy it does claim. Its own text says FCMP++ hides sender,
receiver and amount from an observer able to break elliptic curves "as long as
the observer does not know receiver's addresses", and that internal transfers
stay hidden even then. That is privacy against a quantum observer for some
transactions, with classical keys underneath, which is not the same claim as
post-quantum soundness, and the draft does not make that claim. It keeps one hook
for later, a commitment opening reserved for a future post-quantum migration, and
the 26 December revision goes further than the hook and specifies that migration
in Appendix D: enotes move to a future post-quantum format by a proof over a key
preimage, and no post-quantum key exchange, KEM or signature appears in it.

Addresses change shape: 247 alphanumeric characters starting `xmr1`, against 95
characters today, and old addresses stop being usable when the curve changes.

### 2b. Two choices in the sketch are contested

Issue 167's sketch picks an isogeny-based key exchange (X448 with MIKE) and
SPHINCS+ for spend authorisation. Both picks have published objections in the
same research thread, and neither has been settled.

- **The key exchange (issue 171).** kayabaNerve argues against isogenies on
  scrutiny grounds - lattices have had far more of it, and MIKE could break
  within ten years - and proposes instead a 2 KiB blob per output,
  indistinguishable from random noise, so that an address can choose its own
  key-encapsulation mechanism. The candidates it names are Kopis (M-LWR) and
  Kemeleon, an encoding of ML-KEM; it expects an NTRU variant might also qualify.
  The costs it states are that addresses stop being human-communicable, the chain
  grows 2 KiB per output, and scanning cost becomes a per-address choice. It also
  notes MIKE's two exclusive properties: one key per transaction instead of one
  per output, and human-communicable addresses.
- **The signature (issue 172).** kayabaNerve proposes Raccoon instead of ML-DSA or
  SPHINCS+: an abort-free signer, which matters for multi-party protocols, a
  verification equation close to what exists today, and compatible threshold
  schemes. Against SPHINCS+ it argues that hash-based signatures have no
  public-key randomization, so a transaction's signer would have to be verified
  recursively inside the STARK, two layers of recursion per transaction. The open
  question it raises itself is which Raccoon parameters would survive
  thresholdisation.

## 3. Stage by stage, what a wallet can do

| stage | what has to change on the chain | what a wallet can do at that stage | what this build has today |
| --- | --- | --- | --- |
| today: Ed25519, classical | nothing; this is mainnet | everything it does now, all of it classical: keys, addresses, scanning, and a backup it can seal itself | a recovery harness, disclosure warnings, fresh-subaddress practice, a sealed hybrid backup, and a signature seam that refuses what mainnet does not verify |
| 1. FCMP++ and Carrot | consensus and transaction format changes, described in the issue as fully classical | follow the upgrade; no post-quantum work is possible or needed at this stage, and nothing a wallet does makes the chain post-quantum | nothing to do, and this build does not model either protocol |
| 2. Jamtis | a new addressing protocol compatible with FCMP++, on the 383-bit curves, with privacy against a quantum observer for some transactions | derive, encode and display the new addresses, and scan for payments to them, once the address format and the scanning rules are fixed | out of reach: Jamtis-383 is a draft gist, not a specification, and an address codec written against a draft would be worse than none |
| 3. fully post-quantum protocol | consensus rules for the new proofs and signatures, the new transaction format, and the turnstile that moves coins across | build transactions, sign them with the scheme the chain verifies, prove them, and migrate coins through the turnstile | out of reach: every one of those is a chain-side decision first |

## 4. What can be built now, without the chain

These are the parts of quantum resistance that do not wait for a consensus
change, because they protect data the wallet already holds rather than
transactions the chain must verify:

- **A backup sealed to a hybrid key.** This is shipped: `xzprv/backup`, with two
  key-agreement suites registered - suite 1 is X25519 with ML-KEM-768 and writes
  container version 1, suite 2 is X25519 with HQC-128 and writes version 2 - over
  HKDF-SHA256 and AES-256-GCM with the header as associated data. Neither suite is
  a choice; the slot is the point, and a container whose classical half of the key
  agreement is rewritten with an attacker-held key still does not open.
  `docs/backup-format.md` is the format and the tests. What it buys is narrow and
  real: a copy of a backup taken today does not open later, even against a machine
  that breaks X25519.
- **The signature seam.** `docs/signature-seam.md`: one interface, one caller,
  and a refusal for any scheme mainnet does not verify, so the day a network
  accepts another scheme is a change to one module.
- **Address hygiene, which is classical but is what harvest-now-decrypt-later
  punishes least.** A fresh subaddress per receipt, proven on a local chain, and
  a warning before an address export or a view key is shared. These are in
  `docs/quantum-readiness.md` and the live runs, and they are the practices the
  sketched protocol would take away, not add: issue 167 says unlinkable
  subaddresses are not possible in it.

## 5. What needs the chain, and cannot be built here

- **Post-quantum signatures on a transaction.** Mainnet verifies Ed25519. Until
  a consensus change says otherwise, a post-quantum signature is a rejected
  transaction, not a stronger one.
- **An address format.** An address has to be recognised by every wallet and
  every node, which makes it a chain-level decision. Jamtis-383 drafts that
  decision for the classical 383-bit curves; the post-quantum protocol is a later
  stage, and its addressing is not drafted at all.
- **Key migration for coins already held.** The issue describes migration as a
  turnstile, which is a chain mechanism. A wallet can drive a migration once the
  mechanism exists; it cannot create one, and it cannot move a coin on its own.
- **The proof system.** SPHINCS+ signatures proven inside a recursive zk-STARK,
  and the aggregation of historical blocks, are consensus and node work.
- **The key exchange for outputs.** X448 with MIKE is part of the transaction
  format. A wallet implements it after the format is fixed, not before.

## 6. What is out of reach, stated as such

- **A wallet cannot make the chain post-quantum.** No amount of wallet work
  changes what a node accepts.
- **A wallet cannot protect a transaction it has already published.** Amounts
  and addresses already on chain were encrypted to keys that a future machine
  could derive. The issue's own framing, and `docs/quantum-readiness.md`, call
  this harvest now, decrypt later: it is a privacy loss that happens whether or
  not the coins move again.
- **This build cannot claim readiness for a protocol that is a sketch.** What it
  can claim is narrower: the backup path is hybrid today, and the signature
  choice is one interface with a refusal in front of it.

## 7. What would change this document

- A consensus change on Monero that verifies a post-quantum signature, or an
  address format that carries post-quantum keys. Then stage 2 or 3 stops being
  research and the table above is rewritten against the published rules.
- A published specification for Jamtis-383, or for the protocol sketched in issue
  167. Then a wallet can implement an address codec or a transaction builder
  against something real instead of a guess.
- A decision between the key-exchange candidates in issue 171 and the signature
  candidates in issue 172. Until one is chosen, the costs in the table in
  section 3 are a range, not a number.
- Anything from the research with a date attached. Until then this document
  carries none, on purpose.

## 8. Sources

- `monero-project/research-lab` issue 167, "Fully post-quantum Monero": the
  three-stage roadmap, the protocol sketch, and its stated costs.
- `monero-project/research-lab` issue 171, "Key Exchange Mechanism for a
  Post-Quantum Protocol": the case against isogenies, and the per-output
  encapsulation blob with its candidates and costs.
- `monero-project/research-lab` issue 172, "Raccoon as Monero's Post-Quantum
  Spend-Authorization Signature": the case for Raccoon over ML-DSA and SPHINCS+.
- Jamtis-383, tevador's gist `8fc1e47ef9bce264a614fad71e335801`, versions from
  15 December 2026, most recently 29 December: the addressing draft, the 383-bit
  curves, the 247 character address, what privacy it claims, and the migration
  sketch in Appendix D.
- `monero-project/monero`, `src/crypto`: Ed25519 spend keys and the ring
  signatures built on that curve, which is what mainnet verifies today.
- `xzprv-pq/docs/spec.md`: the hybrid key agreement, with the encodings and the
  failure behaviour. The sealed container's reference implementation is the
  `vault-ml-kem` branch of that repository.
- `docs/quantum-readiness.md`, `docs/backup-format.md`,
  `docs/signature-seam.md`: what this build does about it, and what it does not.
