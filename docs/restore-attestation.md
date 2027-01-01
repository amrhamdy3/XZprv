# The restore attestation: a claim someone else can check

The restore claim (`docs/restore-claim.md`) puts a statement inside a sealed
container, and the restore check compares a restored wallet against it. Both need
the container and its key. An attestation is the same statement, signed, published
on its own, and checkable by someone who has neither.

Status: experimental, synthetic, not audited. No node, wallet or binary is
contacted by anything described here. The signature is **Ed25519**, and this build
implements no post-quantum signature: an attestation is exactly as strong as that
scheme. `docs/quantum-readiness.md` still governs what the project claims.

## 1. What it is for

A sealed backup answers "can anyone read this". The claim answers "what did the
wallet hold when it was sealed". Neither answers the question a third party
actually asks: **is this statement the one the owner signed, and does the chain
agree with it** - without being handed the backup.

So an attestation is a small JSON document, detached from the container, carrying:

| field | meaning |
| --- | --- |
| `schema` | `xzprv-restore-attestation-v1` (`xzprv/attestation.py:49`) |
| `scheme` | the signature scheme; `ed25519` is the only one implemented (`:55`) |
| `public_key` | the key that signed, hex |
| `claim_digest` | `sha256` over the claim's canonical bytes (`:264`) |
| `software`, `created_at` | what wrote it and when the signer says it did. **Informational**: nothing proves either |
| `network`, `anchor`, `addresses`, `receipts`, `total_piconero` | the claim's own summary, copied (`:277`) |
| `signature` | over the canonical bytes of everything above |

`canonical_bytes` (`:270`) is sorted keys, compact separators, the signature field
removed. Two implementations that follow it sign and verify the same bytes; a
signature over a differently-serialised document does not verify, which is the
intended outcome rather than a bug.

The attestation does not replace the claim and does not replace the check. It is
the claim, signed, in a form that leaves the container behind.

## 2. The scheme is a slot with one occupant

Signing goes through `xzprv.crypto.authorise`, the seam the repository already
uses for spend authorisation, so the caller does not change when the scheme does
(`attest` at `:292`, the `authorise` call at `:320`). `scheme_for` (`:177`)
resolves a document's scheme against `xzprv.crypto.SCHEMES`: a name this build knows but does not implement is refused
with **that module's** reason, and an unknown name is refused as unknown. The
verifier does not invent an opinion about ML-DSA or SPHINCS+; it reports the one
the project already holds.

`docs/quantum-phase-plan.md` said stage 3 would run its tests "over two schemes
through the existing seam". That cannot be done honestly today: the second scheme
is a research identifier that this build does not implement, and implementing one
to satisfy a test would pick a primitive the Monero research has not picked
(`docs/quantum-phase-plan.md` section 3). What the tests do instead:

- an attestation made through the seam verifies through the seam, so a new scheme
  is a new `IMPLEMENTED_SCHEMES` entry and nothing above it;
- a document naming `ml-dsa-65` or `sphincs+` is refused at
  `scheme_is_implemented_here` with `xzprv.crypto`'s message, which is the id
  `xzprv.crypto.SCHEMES` carries; `sphincs+-sha2-128s` is not a name this build
  knows and is refused as unknown instead;
- a document naming a scheme that does not exist is refused as unknown.

That is the seam demonstrated, without claiming a scheme.

## 3. The nine checks

Each check has one sentence saying what it proves, in `CHECK_MEANINGS` (`:69`), and
the test suite fails if a check runs without a sentence or a sentence outlives its
check - the rule the restore check already holds.

| check | proves |
| --- | --- |
| `attestation_well_formed` | the document parses as a version 1 attestation |
| `scheme_is_implemented_here` | the scheme is one this build can verify |
| `signature_verifies` | the signature is good over the canonical bytes, under the key the document carries |
| `public_key_is_the_expected_one` | the signer is the key the verifier was told to expect |
| `claim_digest_matches` | the claim handed to the verifier is the claim the attestation names |
| `claim_summary_matches` | the anchor, addresses, receipts and total in the document are the claim's |
| `anchor_block_is_on_chain` | the chain shows a block at the attested height |
| `anchor_hash_matches` | that block's hash is the hash the attestation names |
| `receipts_are_anchored` | each attested receipt's transaction is in the block at its height |

**A check that was not asked for is not a pass.** `verify` (`:440`) runs what it
can from what it was given, and every check it skipped becomes a note saying so:
no expected key means the signer was not pinned; no claim means the digest was not
compared; no chain means nothing was anchored. A report that says `pass` with two
of its checks absent says in the same breath which two, so it cannot be read as
more than it is. The report always ends with the Ed25519 note.

**Nothing is compared across networks.** If the chain's network is not the
attestation's, the anchoring check fails with that sentence instead of comparing a
testnet claim against a mainnet record (`:538`).

## 4. Keys

`attest-keygen` writes a 43-byte key file: `XZPRVATT1`, one byte of kind (secret
`1`, public `2`), one byte of version, and 32 bytes of key (`:57`). The secret file
is written with mode `0o600` and refused if it already exists (`:231`). A public key
file is the same format with kind `2`, so it can be published as is.

The key signs files, not transactions. Monero mainnet verifies Ed25519 for spends
today, but an attestation is not a spend and the two keys are unrelated; the
keygen output says so on stdout rather than leaving it to a doc nobody reads.

## 5. Using it

```console
$ xzprv backup attest-keygen --out signer.key --public-out signer.pub
$ xzprv backup attest --container wallet.xzprv --key wallet.key \
      --signing-key signer.key --out wallet.attestation.json

# someone else, with the attestation and a node:
$ xzprv backup verify-attestation --attestation wallet.attestation.json \
      --public-key signer.pub --chain-daemon 127.0.0.1:38081

# the owner, who also has the container and the claim inside it:
$ xzprv backup verify-attestation --attestation wallet.attestation.json \
      --public-key signer.pub --container wallet.xzprv --key wallet.key \
      --chain-daemon 127.0.0.1:38081
```

`verify-attestation` exits `0` on pass and `1` on fail, printing every check with
its verdict and every note. `--json` emits the same report as one object. `--chain
FILE` reads a recorded chain instead of a node, which is what the tests and the
demo use.

## 5a. Against a node, not only against a record

Stage three was built against a recorded chain, which left the one sentence nobody
had tested: that a stranger with the attestation, the public key and a node can
check it. `scripts/restore_claim_live.py` now does exactly that as part of the
live run: it mines a throwaway testnet chain, seals a claim over what the wallet
held, restores the wallet from its seed, runs the twelve checks against the node,
signs an attestation of the same claim, and verifies it with the node's own
answers as the chain facts - no recorded file anywhere in the path.

Both positions are run against the node. The owner's position supplies the claim,
and the attestation verifies with all nine of its checks. The stranger's position
supplies only the attestation, the public key and the chain: seven checks run and
pass, and the two that need the claim - `claim_digest_matches` and
`claim_summary_matches` - are named as skipped in the notes rather than counted as
passes, which is the same rule the recorded-chain demo holds. The run fails if
either position fails, so a change that broke the stranger's path could not pass.

`evidence/restore-claim-live.json` is one such run. In it the attestation verifies
with all nine of its checks from the owner's position and seven of seven from the
stranger's, and two controls fail where they should: an attestation
whose anchor names another block's hash fails at `signature_verifies`,
`claim_summary_matches` and `anchor_hash_matches` (the document was edited after
signing, and the anchor it now names is not the one its summary and the chain
carry), and the same document checked against a key the verifier was not told to
expect fails at `public_key_is_the_expected_one`.

The `native XMR proofs` CI job runs this script, so the attestation is now checked
against a real `monerod` on every push rather than only in a local demo.

## 6. What it shows, and what it does not

`scripts/restore_attestation_demo.py` runs ten cases over a synthetic claim and a
recorded chain, and writes `evidence/restore-attestation-demo.json`:

- `everything_supplied` - pass, nine of nine;
- `the_container_holds_the_attested_claim` - pass, with the claim read back out of
  the sealed container rather than supplied by hand;
- `stranger_with_only_the_attestation` - pass, with the two absent checks named;
- `tampered_signature` - fails at `signature_verifies`;
- `anchor_of_another_block` - fails at `signature_verifies`, `claim_summary_matches`
  and `anchor_hash_matches`;
- `amount_changed` - fails at `signature_verifies` and `claim_summary_matches`;
- `signed_by_another_key` - fails at `public_key_is_the_expected_one`;
- `research_scheme` - fails at `scheme_is_implemented_here`;
- `chain_of_another_network` - fails at `anchor_block_is_on_chain`;
- `a_claim_that_is_not_the_one_attested` - fails at `claim_digest_matches`.

**It proves** that the key signed exactly those bytes; that the claim inside the
container is the claim the attestation names, when both are supplied; that each
attested receipt's transaction is in the block the chain shows at its height; and
that a third party with the attestation, the key and a chain can check all of that
without the container or the wallet.

**It does not prove** who the key belongs to - a signature proves a key signed, not
that the key is the person you think; that the wallet held nothing else beyond the
restore check's own statement about it; when the container was sealed or the
attestation made; an amount on a chain where amounts are hidden, which stays the
wallet's decryption and carries `amount_source` in the claim; or anything
post-quantum.

It is not audit, not production readiness, and not a post-quantum transaction. It
is a claim, signed, and a check that a stranger can run.
