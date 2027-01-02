# The sealed backup: a file encrypted to a hybrid key

`xzprv.backup` seals a wallet file or a backup to a public key that is X25519 and
ML-KEM-768 at once, and opens it again with the matching secret key. It is the
part of the post-quantum work that ships here: a backup that leaves the machine
is a ciphertext somebody else may keep, and this is what stops a copy taken
today from being read later.

Status: experimental, not audited, and not a post-quantum wallet. See
`docs/quantum-readiness.md` for what the project as a whole claims and does not.

## 1. What it protects against, and what it does not

If a backup opens with X25519 alone, a machine running Shor's algorithm recovers
the recipient key from the public key the container itself carries, and reads
the backup years later without the owner ever learning it happened. Sealing to
X25519 **and** ML-KEM-768 removes that: the container is designed so that it
opens only when both halves are broken.

What it does not do, stated because these are the claims people assume:

- **It is not a post-quantum wallet.** Monero mainnet authorises a spend with
  ring signatures (CLSAG) built on the Ed25519 curve, and rejects a transaction
  carrying a post-quantum signature, so no wallet can spend with one today. Nothing here signs anything and nothing here touches a chain.
- **A passphrase-encrypted file gains nothing here.** That key is attacked by
  guessing the passphrase, and AES-256 keeps roughly 128 bits against Grover, so
  the post-quantum half has nothing to add on that path. The gain is specific to
  a backup sealed to a public key and stored where another party can copy it.
- **It hides the file, not the fact of the file.** The container's length
  reveals the plaintext length to within a byte, and nothing here hides when a
  backup was made.
- **The primitives are third-party libraries**, `cryptography` for X25519,
  HKDF-SHA256 and AES-256-GCM, and `pqcrypto` for the KEM. `pqcrypto` is Backbone
  Technologies Ltd.'s project (Apache-2.0, `github.com/backbone-hq/pqcrypto`), and
  the pin `>=1.0` selects which of its two lines runs: 1.0.0 is a single compiled
  Rust extension built with PyO3/maturin, while the 0.3 and 0.4 releases of the
  same project are CFFI bindings to the C reference code. Different code, not a
  different wrapper around the same code. None of it is an audited wallet
  implementation and this build does not pretend otherwise.

## 2. The container

All integers are big-endian. Everything before the ciphertext is the header, and
the header is the AEAD's associated data.

```
offset  field                                        bytes
0       magic "XZPQVLT1"                               8
8       version, 0x01                                  1
9       kind: 0x01 wallet, 0x02 backup                 1
10      key derivation: 0x01 HKDF-SHA256               1
11      AEAD: 0x01 AES-256-GCM                         1
12      KEM public key length, 1230                    4
16      KEM public key, composite encoding          1230
1246    KEM ciphertext length, 1134                    4
1250    KEM ciphertext, composite encoding          1134
2384    nonce, random                                12
2396    ciphertext, then the 16-byte GCM tag
```

A header is 2,396 bytes and the tag is 16, so a container is **2,412 bytes**
larger than the file it carries.

The key is `HKDF-SHA256(ikm = hybrid shared secret, salt = empty, info =
"xzprv-pq-vault-v1" || version || kind || AEAD id)`. The kind is in the info
string and in the associated data, so a container relabelled from wallet to
backup both derives a different key and fails authentication. A fresh ephemeral
X25519 key and a fresh ML-KEM encapsulation are made for every seal, so every
container has its own key and the random nonce cannot repeat under a key that is
never reused.

The hybrid secret is the transcript hash defined in `xzprv-pq/docs/spec.md`
section 3: SHA-256 over both shared secrets, both ciphertexts and both public
keys, so a rewritten classical half changes the secret instead of being ignored.

A parser rejects: a container shorter than the minimum for its version - 2,412
bytes for version 1, and 33 + n + m + 16 for version 2; a wrong magic; an
unknown version, kind, key-derivation identifier or AEAD identifier; a component
length that is not the one the format fixes; key material that is not a valid
composite encoding; any change to the header, which the AEAD catches; a container
whose recipient key is not the one presented; and key material whose X25519 half
is not a point this build accepts, which is a refusal like the rest rather than
an exception escaping the package.

## 3. Versions, and why this one is version 1

The container states its version, and `xzprv.backup.FORMATS` is the list of
versions this build opens: `1: "xzprv-sealed-v1"` and `2: "xzprv-sealed-v2"`. A
version that is not on the list is refused with its number in the message rather
than guessed at.

Version 2 exists for one reason: **the key agreement is a slot, not a choice.**
Version 1's post-quantum half is ML-KEM-768, fixed in the layout and in the
encoding's algorithm identifiers. Version 2 adds one byte - the key-agreement
suite - and reads the two key-material lengths from the file, because a suite
brings its own lengths:

```
0       magic "XZPQVLT1"                           8
8       version 0x02, kind, KDF id, AEAD id, suite  5
13      KEM public key length                      4
17      KEM public key, composite encoding         n
17+n    KEM ciphertext length                      4
21+n    KEM ciphertext, composite encoding         m
21+n+m  nonce, random                             12
```

For suite 2 the lengths are 2,287 bytes of public key and 4,479 bytes of
ciphertext, so the header is 33 + n + m = 6,799 bytes and a container is 6,815
bytes larger than the file it carries - measured on a suite-2 container sealed by
this build, not copied from the version 1 table. A parser reads both lengths from
the file rather than assuming them, which is the point of the slot.

Two suites are carried (`xzprv/backup/kems.py`):

| suite | agreement | container | status |
| --- | --- | --- | --- |
| 1 | X25519 + ML-KEM-768 | version 1 | the suite the shipped container uses |
| 2 | X25519 + HQC-128 | version 2 | carried to prove the slot is a slot |

Suite 2 is code-based rather than lattice-based, which is why it is the one used
to demonstrate the slot: a second lattice KEM would leave open the question of
whether the slot is really a slot or an alias. **Neither suite is a
recommendation.** Monero's research has not chosen a primitive - research-lab
#167 argues for isogenies, #171 against them and against Kyber on patent
grounds, #172 proposes Raccoon for signatures - and this repository does not
choose for it. What is claimed is narrow and testable: a different KEM is a new
suite number and a new container version, and nothing above the container moves.

Suite 1 keeps writing **version 1**, not version 2, so a container sealed today
still opens in the implementations that already read it. A container sealed to
suite 2 is version 2, and this build is the only implementation tested against
it. A key from one suite does not open a container from another; the refusal
names both suites rather than saying "wrong key".

HQC is not a published standard. NIST selected it on 11 March 2025 as the backup
KEM to ML-KEM (NIST IR 8545) and has published no FIPS for it: as of 29 December
2026 there is no initial public draft, and NIST IR 8547 (October 2026) lists a
FIPS specifying HQC as still under development. The number `pqcrypto` labels it
with, "FIPS 207", is the number reserved for that future standard, not a standard
that exists today. Suite 2 is carried to prove the slot is a slot, and its KEM
being unpublished is one more reason it is not a recommendation.

One check differs between the suites. For ML-KEM-768 the public key sits inside
the secret key at a fixed offset, so a key file whose stored public half is not
the one inside the secret key is refused as damaged, up front. HQC's secret key
carries no public key and this build does not know an offset for one, so suite 2
has no key-file damage check: a mismatched key file is not caught there, and the
container fails to authenticate instead. That is deliberate - refusing to guess
at a layout - and it is the only check the two suites do not share.

The format shipped here is version 1 unchanged, the one `xzprv-pq/docs/vault.md`
specifies and the Android build in `android-vault` writes. A new number was not
invented for this move, because a version that names the same fields, the same
algorithms and the same layout would claim a change that did not happen, and a
reader that accepted it would be accepting a format nobody reviewed. A future
change gets a new number and a new entry in `FORMATS`; containers written today
keep opening because the reader dispatches on the number.

That is what backward compatibility means here, and it is tested against bytes
this repository did not produce: `tests/data/backup-v1-legacy.json` holds a
backup sealed by the reference implementation in xzprv-pq (`vault-ml-kem` branch,
commit c134dfc), with the secret key that opens it. The test opens it and
compares the plaintext byte for byte. In the other direction, a container this
code sealed was opened by that reference implementation during this work; that
direction is not in the suite because it needs a second checkout, and it is
recorded in the commit message rather than claimed here.

## 4. Keys

The container format deliberately defines no encoding for a secret key. The
secret key lives in a file that names itself as this application's:

```
secret key file = magic "XZPVAULTKEY" | version 0x01
                | X25519 secret (32) | ML-KEM-768 secret (2400)
                | ML-KEM-768 public (1184)

suite 2 and later: magic "XZPVAULTKEY" | version 0x02 | suite id
                | X25519 secret (32) | the suite's secret | the suite's public
```

3,628 bytes for version 1, and 4,607 bytes for a suite 2 key file, because
HQC-128's secret and public halves are longer than ML-KEM-768's: the two lengths
come from the suite the key names, not from this table. The ML-KEM public key is
carried beside the secret key because the decapsulator needs it to rebuild the same transcript. It is also checked against
the copy inside the ML-KEM secret key when the key is constructed, so a key file
whose two halves disagree is refused as damaged, at the point it is read, instead
of failing later as a container sealed to the wrong key.

A public key travels as text, one line saying what it is and then base64:

```
xzprv-pq KEM public key v1
<base64 of the 1,230-byte composite encoding>
```

The fingerprint is SHA-256 of that composite encoding, upper-case hex in 16
groups of four characters. It covers both halves, so a key whose classical half
was swapped for another is a different fingerprint. The Android build computes
the same string from the same bytes, which is what makes it something two people
can compare out of band.

## 5. Commands

```
python3 -m pip install 'xzprv[backup]'          # cryptography and pqcrypto
python3 -m xzprv backup keygen --out backup.key --public-out backup.pub
python3 -m xzprv backup seal --to backup.pub --in wallet.json --out wallet.xzprv --kind backup
python3 -m xzprv backup describe --in wallet.xzprv
python3 -m xzprv backup open --key backup.key --in wallet.xzprv --out wallet.recovered.json
```

`describe` reads the header with no key and no libraries beyond Python, which is
the check a person runs before installing anything. `open` writes nothing when
the container does not open.

## 6. What the tests hold

`tests/test_backup.py`, 74 tests at main, and `tests/test_backup_open_guards.py`, 9:

- **Round trip and format**: a backup and a wallet file round trip byte for
  byte, an empty file does too, a sealed file round trips through the
  filesystem, no part of the plaintext appears in the container, two seals of one
  file differ, the overhead is the documented 2,412 bytes, the header lengths
  match the composite encoding, a new container records its format and version,
  `describe` reads the header without a key, and the fingerprint covers both
  halves;
- **The old container**: a container written by the reference implementation
  still opens byte for byte, it reports format `xzprv-sealed-v1` version 1, it
  does not open under another key, it is not opened as a wallet, its public key
  encoding parses and re-encodes to the same bytes, and the fixture is the
  container its recorded SHA-256 names;
- **Refusals**: a flipped ciphertext byte, tag byte and nonce; a relabelled
  kind; four truncation points; a trailing byte; a bad magic; an unknown
  version, key derivation, AEAD identifier and kind; a wrong recipient key; a
  wrong public-key and ciphertext length field; a mislabelled algorithm inside
  the composite encoding; a file over the 64 MiB limit; key material whose
  X25519 half is not a point this build accepts, on both the sealing and the
  opening side, refused as a `BackupError`; and the case that
  matters, a container whose classical half was rewritten with an X25519 key
  whose secret the attacker holds, in the ciphertext and in the header, which
  still does not open;
- **Key files**: round trip, the documented length, a wrong length, magic and
  version, a stored public half that is not the one inside its secret key
  (refused as damaged), and the three accepted public key forms with two
  refusals;
- **Size before reading**: a file over the limit is refused from a `stat`, with
  the read proved not to happen, through `open_file` and through `describe`; and
  the payload is decrypted through a view of the container rather than a copy of
  it;
- **The command line**: keygen, seal, describe and open, a tampered container
  refused with no output file written, and the help and no-subcommand paths;
- **Without the extra**: a container's header and a key file are still readable
  with no key-agreement library installed, and the key operations say which
  extra installs them. The rest of this file's tests skip on a checkout without
  the extra, the way the live XMR checks skip without Monero binaries.

## 7. Where this plugs in

`backup.seal` and `backup.open_container` are the whole interface: bytes in, a
container out; a container and a key in, bytes out. `seal_file` and `open_file`
are the same two over a path. `open_file` checks the file's size before it reads
it, so a container a stranger sent cannot cost the process more than the limit in
memory; `describe` is guarded the same way on the command line, which is where a
person meets a file from someone else first. Nothing in this package knows what
a wallet is, which is deliberate: the wallet decides what it puts in the
container, and this layer decides only how the container is built and when it
refuses to open.

The wallet's own key material belongs to the native engine and never enters this
package. What is sealed here is whatever the caller hands over: an exported
wallet file, a backup, or any other bytes.
