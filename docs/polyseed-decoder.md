# The polyseed decoder

`scripts/polyseed_decode.py` turns a 16-word polyseed phrase into the wallet it
stands for: the 32-byte polyseed key, the spend and view secret keys, their
public keys, and a Monero address. It is here so the restore matrix has a second
implementation to compare an engine against.

It is **ours, and it is not an independent audit**. A decoder that agrees with
this repository's own expectations proves nothing about polyseed; a decoder that
agrees with values published by people who never saw this tree proves something.
That is the difference this file exists to record, and the reason every vector
below is somebody else's number.

## What it is not

- **Not an audit of the format or of the reference implementation.** It reads
  the format the way the reference defines it. A defect in the reference would be
  reproduced here, not caught.
- **Not a wallet.** It derives keys and an address; it does not scan a chain,
  build a transaction or sign.
- **Not a general Monero seed tool.** It decodes polyseed only. It does not
  decode the 25-word legacy seed.
- **Monero's seed offsetting is applied, and only through this tree's own hash.**
  Monero treats a passphrase given for a *plain* polyseed as an offset, not as a
  decryption key: `polyseed.cpp`'s `generate_secret_key` sends that case through
  `cryptonote::decrypt_key`, which is `sc_sub(key, cn_slow_hash(passphrase))` on
  the reduced spend key. The decoder applies exactly that, and the
  `cn_slow_hash` it uses is `scripts/cn_slow_hash.py`, this tree's own
  implementation, held to Monero's published vectors by
  `tests/test_cn_slow_hash.py`. So the offset is no longer a case the decoder
  refuses (`PassphraseNotNeeded` is kept for callers that catch it, and is no
  longer raised), and it is not the engine agreeing with itself either: Monero's
  functional test restores the phrase
  `pulse tone truth head invite orphan sock wet crumble oven price corn pilot antenna luxury strategy`
  with passphrase `abc` and expects
  `49PemLZHxP1hCUsbcRZVrAJWBjn7dYi9UQGEqTVAo3hWY1a8PD14Mdcf2fNC5QN3iM6XahTc9qdMi2W3i75C2KU5B7ZDiqn`,
  and `tests/test_polyseed_decoder.py` asserts that address. A phrase that is
  *encrypted* with a passphrase is the format's own mechanism and is handled
  above, separately.
- **Not the exception in `docs/architecture.md` that says this repository derives
  no key on the wallet path.** That line is about the wallet path: the package
  still derives no key and signs nothing. This script is a separate, test-only
  derivation that exists to check an engine, and it is the one place in the tree
  where key derivation is implemented in Python.

## The command

    python3 scripts/polyseed_decode.py --phrase "<16 words>" --json
    python3 scripts/polyseed_decode.py --phrase "<16 words>" --passphrase "<the passphrase>" --json

Options: `--phrase` (required), `--passphrase` (only for a phrase whose encrypted
feature bit is set), `--coin` (`monero` by default; `aeon`, `wownero` and
`beldex` are the other flags the format defines), `--network` (`mainnet` by
default, or `stagenet`, `testnet`), and `--json`.

On success it exits 0 and prints one JSON object:

| field | meaning |
| --- | --- |
| `address` | the address for the requested network; a mainnet address starts with `4` |
| `spend_secret_key`, `view_secret_key` | 32-byte scalars, hex |
| `spend_public_key`, `view_public_key` | 32-byte points, hex |
| `key_hex` | the 32-byte polyseed key, before the spend key's reduction |
| `secret_hex` | the 19-byte secret the phrase carries (after decryption, if there is a passphrase) |
| `birthday_index`, `birthday_utc` | the embedded wallet birthday |
| `features`, `features_encoded` | the feature bits used for the key, and the bits the phrase itself carries |
| `encrypted` | whether the phrase carries the passphrase bit |
| `passphrase` | the passphrase used, or null |
| `warnings` | what the decoder wants a reader to know, such as user feature bits or a likely wrong passphrase |

On a phrase that is not a polyseed it exits 2 and prints
`{"error": "<class>", "message": "...", "phrase": "..."}`. It never prints a
half-decoded phrase: a caller either has an address or has a refusal.

## The derivation, and where each constant comes from

1. **Words to coefficients.** Each word is its index in the 2048-word list. A
   word may be given in full, or as a prefix of four or more characters that
   matches exactly one word, which is what the reference accepts. The coin flag
   is XORed into the second coefficient.
2. **Checksum.** The phrase is a polynomial over GF(2^11) and its value at x = 2
   must be zero (Horner, with the field multiplication from `src/gf.c`). A phrase
   from another coin fails here.
3. **Bit layout.** 150 secret bits, 5 feature bits, 10 birthday bits, spread one
   extra bit per word so that no two phrases are likely to share a word in the
   same position.
4. **Passphrase.** If the encrypted bit (16) is set, the passphrase is the
   decryption key: the secret is XORed with PBKDF2-HMAC-SHA256 of the NFKD form
   of the passphrase, salt `POLYSEED mask` + NUL + two `0xff`, 10000 iterations.
   The encrypted bit is then cleared and the key is derived from the decrypted
   seed. A wrong passphrase cannot be detected by the format, so the decoder
   derives the wallet that passphrase gives and says in `warnings` that the
   feature bits are not the ones an encrypted seed decodes to.
5. **Key.** PBKDF2-HMAC-SHA256 over the 19-byte secret zero-padded to 32 bytes,
   salt `POLYSEED key` + NUL + three `0xff` + coin + birthday + features (four
   little-endian bytes each) + four zero bytes, 10000 iterations, 32 bytes.
6. **Keys and address.** `spend = sc_reduce32(key)`, `view =
   sc_reduce32(keccak256(spend))`, public keys by the ed25519 base point, and the
   address is Monero's base58 of the network byte, the two public keys and the
   first four bytes of keccak256 of those.

The primitives are implemented in the script rather than imported: keccak-256
(which is not SHA3-256), the ed25519 base point, the scalar reduction, and
Monero's base58. `scripts/requirements-polyseed-decoder.txt` says the same in the
form a dependency surface is usually stated in, and
`tests/test_polyseed_decoder.py` asserts that the package and the release gate
never read it.

## The vectors it is checked against

All of these are in `tests/test_polyseed_decoder.py`, which fails loudly if any
value disagrees. Nothing here was generated by this decoder.

| what is checked | published value | where it comes from |
| --- | --- | --- |
| the phrase `g_phrase_en1` and its four-letter-prefix and trailing-space forms decode to the published 19-byte secret, birthday index 1, features 0 | secret `dd76e735…016733` | [tevador/polyseed `tests/tests.c`](https://github.com/tevador/polyseed/blob/master/tests/tests.c): `g_phrase_en1`, `rand_bytes1`, `SEED_TIME1` |
| two phrases that are not the start of a wordlist word are refused | `POLYSEED_ERR_LANG` | the same file: `g_phrase_en3`, `g_phrase_en4` |
| the same phrase under the AEON coin fails its checksum | `POLYSEED_ERR_CHECKSUM` | the same file: `test_decode_en_coin` |
| the key derivation's exact PBKDF2 password and salt | `dd76…3300…` and `504f…0000…` | the same file: the assertions inside `pbkdf2_dummy1` |
| a published serialized seed reproduces its own checksum | secret `c6cc…7039`, checksum `0x636` | the same file: `g_store_long_phrase` |
| the encrypted vector decodes to the published secret and the published key derivation inputs | secret `67b9…0e3b`, salt `504f…01000000` | the same file: `rand_bytes3`, `SEED_TIME3`, `pbkdf2_dummy3`. The phrase itself (`stuff used jungle …`) was produced by the reference implementation built from those constants, not published as a string |
| the Jamtis-383 phrase gives tevador's published polyseed key | `40be31fe…23fc88` | tevador's Jamtis-383 gist (feature bit 1 set, so a Monero wallet refuses this phrase: KDF check only) |
| keccak-256 of the empty string and of `abc` | `c5d24601…a470`, `4e03657a…6c45` | the widely published keccak-256 digests (the padding SHA3-256 does not share) |
| keccak-256 then scalar reduction | three `hash_to_scalar` vectors | Monero's [`tests/crypto/tests.txt`](https://github.com/monero-project/monero/blob/master/tests/crypto/tests.txt) |
| the ed25519 base point | three `secret_key_to_public_key` vectors | the same file |
| address encoding | the mainnet address for a serialized key pair | Monero's [`tests/unit_tests/base58.cpp`](https://github.com/monero-project/monero/blob/master/tests/unit_tests/base58.cpp) |
| a phrase and the addresses it produces on mainnet, stagenet and testnet, and a second phrase with birthday 2027-01-01 | `47AjPj7…HJHWAuRf` and `44PqxPe…14RZys9` | the reference build of 2 Jan 2027, which checked both paths against monero-python and against a mainnet address from Monero's own tests |
| a phrase Monero's own functional tests restore, and the spend secret it derives | address `455jFA8H…GogCzt` | Monero's [`tests/functional_tests/wallet.py`](https://github.com/monero-project/monero/blob/master/tests/functional_tests/wallet.py), asserted on every Monero CI run. The spend secret reported for it elsewhere is the same scalar *unreduced*: the decoder returns the reduced one a wallet stores, and the test compares the two modulo the group order |
| a phrase monero master (a9f6afe1) created a wallet from and restored on a regtest chain: spend key, view key, birthday and address | `379c30e2…247280e`, `fd2195eb…586f06`, birthday `1798812252` | that engine's own output, 2 Jan 2027. The engine's chain used the stagenet network byte, so the cell compares key material and not address strings |

What these vectors cannot show is that the composition is right for a phrase
nobody published an address for. That is the matrix cell's job: the cell derives
the address here and requires the engine's restore to land on the same one, so
the two implementations are compared with each other rather than one of them
being compared with itself.
