# cn_slow_hash, ours, checked against Monero's vectors

`scripts/cn_slow_hash.py` is XZprv's own implementation of CryptoNight v0: the
hash Monero's wallet applies to a passphrase before it turns it into a key
offset. It exists because the polyseed decoder in this tree (`docs/polyseed-decoder.md`)
needs it: Monero applies a passphrase given for a *plain* polyseed as an offset,
`sc_sub(key, cn_slow_hash(passphrase))`, and the decoder now applies that itself
rather than refusing the case. Monero's functional test phrase with passphrase
`abc` reproduces its published address through the two scripts together, and
`tests/test_polyseed_decoder.py` holds it to that address.

It is written from Monero's own sources - `src/crypto/slow-hash.c` (the portable
fallback), `aesb.c`, `blake256.c`, `groestl.c`, `jh.c`, `skein.c` - and not from
anyone's summary of them.

## What it does

`cn_slow_hash(data)` takes bytes and returns 32 bytes, in Monero's order:

1. keccak-1600 over the input, with the original Keccak padding (`0x01`, not
   SHA-3's `0x06`), keeping the raw 200-byte state;
2. a 2 MB scratchpad filled by AES pseudo rounds (ten AES rounds per 16-byte
   block, with the AES-256 key schedule of the state's first 32 bytes);
3. 2^20 iterations of the two-step inner loop: an AES round keyed by the current
   value, a read-modify-write of the scratchpad, a 128-bit multiply, and the
   swaps and adds Monero's loop performs;
4. a second AES pass that folds the scratchpad back into the state;
5. one keccak permutation, then the finalizer the first state byte picks
   (`byte & 3`): blake-256, groestl-256, jh-256 or skein.

## Where the vectors came from

Every vector is Monero's, copied byte for byte from `monero-project/monero`,
`tests/hash/`, into `tests/data/cn_slow_hash/`:

| file | what it checks | vectors |
| --- | --- | --- |
| `tests-slow.txt` | `cn_slow_hash` itself, CryptoNight v0 | 4 |
| `extra-blake.txt` | the blake-256 finalizer | 321 |
| `extra-groestl.txt` | the groestl-256 finalizer | 321 |
| `extra-jh.txt` | the jh-256 finalizer | 321 |
| `extra-skein.txt` | the skein finalizer | 321 |

The format is Monero's: `<expected-hex> <data-hex-or-x>`, where `x` is the empty
input and extra tokens are ignored (`tests/hash/main.cpp`, `tests/hash/io.h`).
`tests/test_cn_slow_hash.py` runs all of them, asserts the file lengths so a
shrinking file cannot pass, and fails with the first disagreeing vector.

One detail that is easy to get wrong and worth writing down: Monero's `skein.c`
defines `SKEIN_256_NIST_MAX_HASHBITS` as `0`, so `skein_hash(256, ...)` routes
256 bits through the **512-bit** context. Monero's "skein-256" is Skein-512
truncated to 256 bits, not Skein-256. The same file's `Process_Block` takes the
final block's tweak position from `ctx->h.bCnt`, so an empty message is processed
at position 0, not 64.

## What it is not

It is not an independent audit of CryptoNight and it is not a claim that the hash
is safe. It is one more implementation, ours, and it is worth what the day's
vectors say it is worth. It is also not fast: about 13 seconds per hash in pure
Python, which is enough to check vectors and nothing else.

It is standard library only, on purpose. `scripts/requirements-cn-slow-hash.txt`
states that dependency surface, and the package and the release gate never
install it.

## Usage

```
python3 scripts/cn_slow_hash.py --hex 6465206f6d6e69627573206475626974616e64756d
python3 scripts/cn_slow_hash.py --text "the quick brown fox"
python3 scripts/cn_slow_hash.py --self-check
```
