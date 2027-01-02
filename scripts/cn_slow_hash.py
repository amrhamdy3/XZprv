#!/usr/bin/env python3
# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""CryptoNight v0 (cn_slow_hash) in pure Python, validated against Monero's vectors.

This is XZprv's own cn_slow_hash: the hash Monero's wallet uses to turn a
passphrase into a key offset, and the one piece the polyseed decoder in this tree
deliberately does not implement (docs/polyseed-decoder.md says so and refuses a
plain seed plus passphrase for that reason).

It is written from Monero's own sources - src/crypto/slow-hash.c (the portable
fallback), src/crypto/aesb.c, src/crypto/blake256.c, groestl.c, jh.c, skein.c -
and it is held to Monero's published test vectors, not to itself:

  tests/data/cn_slow_hash/tests-slow.txt         CryptoNight v0, 4 vectors
  tests/data/cn_slow_hash/extra-blake.txt        the finalizer, 321 vectors
  tests/data/cn_slow_hash/extra-groestl.txt      the finalizer, 321 vectors
  tests/data/cn_slow_hash/extra-jh.txt           the finalizer, 321 vectors
  tests/data/cn_slow_hash/extra-skein.txt        the finalizer, 321 vectors

Those files are copied byte for byte from monero-project/monero, tests/hash/.
The test that runs them is tests/test_cn_slow_hash.py and it fails loudly if any
vector stops matching.

What this is not: an independent audit of CryptoNight, and not a claim that
Monero's hash is safe. It is one more implementation, ours, and it is worth
exactly what the day's vectors say it is worth.

Speed: pure Python, about 13 seconds for one cn_slow_hash on a 2026 laptop CPU.
That is fine for checking vectors and useless for mining. It is not optimised
and it does not pretend to be; the AES round and the scratchpad loop are the
obvious places to spend effort if that ever matters.

Standard library only, on purpose. There is no package to install, nothing to
pin, and nothing shared with the package or the release gate.

One trap worth recording, because it costs a day if you meet it cold: Monero's
skein.c defines SKEIN_256_NIST_MAX_HASHBITS as 0, so `skein_hash(256, ...)`
routes 256 bits through the 512-bit context. Monero's "skein-256" is Skein-512
truncated to 256 bits, not Skein-256. The finalizer here is that one.

Usage:
  python3 scripts/cn_slow_hash.py --hex 6465206f6d6e69627573206475626974616e64756d
  python3 scripts/cn_slow_hash.py --text "the quick brown fox"
  python3 scripts/cn_slow_hash.py --self-check
"""

from __future__ import annotations

import argparse
import sys

M64 = (1 << 64) - 1


# ------------------------------------------------------------------ keccak-1600
# Monero absorbs with the original Keccak padding (0x01), not SHA-3's 0x06, and
# cn_slow_hash needs the raw 200-byte state, so the permutation is exposed here
# rather than only a keccak-256 digest.
# Monero absorbs with the original Keccak padding (0x01), not SHA-3's 0x06, and
# cn_slow_hash needs the raw 200-byte state, so the permutation is exposed here
# rather than only a keccak-256 digest.


MEMORY = 1 << 21
ITER = 1 << 20
AES_BLOCK = 16
INIT_SIZE_BLK = 8
INIT_SIZE_BYTE = INIT_SIZE_BLK * AES_BLOCK

# ---------------------------------------------------------------- keccak-1600
RC = [0x0000000000000001, 0x0000000000008082, 0x800000000000808A, 0x8000000080008000,
      0x000000000000808B, 0x0000000080000001, 0x8000000080008081, 0x8000000000008009,
      0x000000000000008A, 0x0000000000000088, 0x0000000080008009, 0x000000008000000A,
      0x000000008000808B, 0x800000000000008B, 0x8000000000008089, 0x8000000000008003,
      0x8000000000008002, 0x8000000000000080, 0x000000000000800A, 0x800000008000000A,
      0x8000000080008081, 0x8000000000008080, 0x0000000080000001, 0x8000000080008008]
_KC_ROT = [0, 1, 62, 28, 27, 36, 44, 6, 55, 20, 3, 10, 43, 25, 39, 41, 45, 15, 21, 8,
        18, 2, 61, 56, 14]
KC_ROT = _KC_ROT  # indexed x + 5*y


def _rol(v, n):
    n &= 63
    return ((v << n) | (v >> (64 - n))) & M64 if n else v


def keccak_f(a):
    for rnd in range(24):
        c0 = a[0] ^ a[5] ^ a[10] ^ a[15] ^ a[20]
        c1 = a[1] ^ a[6] ^ a[11] ^ a[16] ^ a[21]
        c2 = a[2] ^ a[7] ^ a[12] ^ a[17] ^ a[22]
        c3 = a[3] ^ a[8] ^ a[13] ^ a[18] ^ a[23]
        c4 = a[4] ^ a[9] ^ a[14] ^ a[19] ^ a[24]
        d0 = c4 ^ _rol(c1, 1)
        d1 = c0 ^ _rol(c2, 1)
        d2 = c1 ^ _rol(c3, 1)
        d3 = c2 ^ _rol(c4, 1)
        d4 = c3 ^ _rol(c0, 1)
        for y in range(0, 25, 5):
            a[y] ^= d0
            a[y + 1] ^= d1
            a[y + 2] ^= d2
            a[y + 3] ^= d3
            a[y + 4] ^= d4
        b = [0] * 25
        for x in range(5):
            for y in range(5):
                b[y + 5 * ((2 * x + 3 * y) % 5)] = _rol(a[x + 5 * y], KC_ROT[x + 5 * y])
        for y in range(0, 25, 5):
            for x in range(5):
                a[x + y] = b[x + y] ^ ((~b[(x + 1) % 5 + y]) & b[(x + 2) % 5 + y]) & M64
        a[0] ^= RC[rnd]
    return a


def keccak_state(data):
    """Monero's hash_process: absorb with the original 0x01 Keccak padding,
    return the 200-byte state."""
    rate = 136
    msg = bytearray(data)
    msg.append(0x01)
    while len(msg) % rate:
        msg.append(0)
    msg[-1] |= 0x80
    a = [0] * 25
    for off in range(0, len(msg), rate):
        blk = msg[off:off + rate]
        for i in range(rate // 8):
            a[i] ^= int.from_bytes(blk[i * 8:i * 8 + 8], 'little')
        keccak_f(a)
    return b''.join(v.to_bytes(8, 'little') for v in a)


# ---------------------------------------------------------------- blake-256
# Monero's blake256.c, the CryptoNight finalizer.
# Monero's blake256.c (the CryptoNight finalizer), with its own SIGMA schedule.

SIGMA = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
    [14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3],
    [11, 8, 12, 0, 5, 2, 15, 13, 10, 14, 3, 6, 7, 1, 9, 4],
    [7, 9, 3, 1, 13, 12, 11, 14, 2, 6, 5, 10, 4, 0, 15, 8],
    [9, 0, 5, 7, 2, 4, 10, 15, 14, 1, 11, 12, 6, 8, 3, 13],
    [2, 12, 6, 10, 0, 11, 8, 3, 4, 13, 7, 5, 15, 14, 1, 9],
    [12, 5, 1, 15, 14, 13, 4, 10, 0, 7, 6, 3, 9, 2, 8, 11],
    [13, 11, 7, 14, 12, 1, 3, 9, 5, 0, 15, 4, 8, 6, 2, 10],
    [6, 15, 14, 9, 11, 3, 0, 8, 12, 2, 13, 7, 1, 4, 10, 5],
    [10, 2, 8, 4, 7, 6, 1, 5, 15, 11, 9, 14, 3, 12, 13, 0],
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15],
    [14, 10, 4, 8, 9, 15, 13, 6, 1, 12, 0, 2, 11, 7, 5, 3],
    [11, 8, 12, 0, 5, 2, 15, 13, 10, 14, 3, 6, 7, 1, 9, 4],
    [7, 9, 3, 1, 13, 12, 11, 14, 2, 6, 5, 10, 4, 0, 15, 8],
]
CST = [
    0x243F6A88, 0x85A308D3, 0x13198A2E, 0x03707344,
    0xA4093822, 0x299F31D0, 0x082EFA98, 0xEC4E6C89,
    0x452821E6, 0x38D01377, 0xBE5466CF, 0x34E90C6C,
    0xC0AC29B7, 0xC97C50DD, 0x3F84D5B5, 0xB5470917,
]
M32 = 0xFFFFFFFF


def _rot(x, n):
    return ((x << (32 - n)) | (x >> n)) & M32


class Blake256:
    def __init__(self):
        self.h = [0x6A09E667, 0xBB67AE85, 0x3C6EF372, 0xA54FF53A,
                  0x510E527F, 0x9B05688C, 0x1F83D9AB, 0x5BE0CD19]
        self.s = [0, 0, 0, 0]
        self.t = 0
        self.buf = bytearray()
        self.nullt = 0

    def _compress(self, block):
        m = [int.from_bytes(block[4 * i:4 * i + 4], "big") for i in range(16)]
        v = list(self.h) + [self.s[0] ^ 0x243F6A88, self.s[1] ^ 0x85A308D3,
                            self.s[2] ^ 0x13198A2E, self.s[3] ^ 0x03707344,
                            0xA4093822, 0x299F31D0, 0x082EFA98, 0xEC4E6C89]
        if not self.nullt:
            v[12] ^= self.t & M32
            v[13] ^= self.t & M32
            v[14] ^= (self.t >> 32) & M32
            v[15] ^= (self.t >> 32) & M32
        for i in range(14):
            s = SIGMA[i]

            def g(a, b, c, d, e):
                v[a] = (v[a] + (m[s[e]] ^ CST[s[e + 1]]) + v[b]) & M32
                v[d] = _rot(v[d] ^ v[a], 16)
                v[c] = (v[c] + v[d]) & M32
                v[b] = _rot(v[b] ^ v[c], 12)
                v[a] = (v[a] + (m[s[e + 1]] ^ CST[s[e]]) + v[b]) & M32
                v[d] = _rot(v[d] ^ v[a], 8)
                v[c] = (v[c] + v[d]) & M32
                v[b] = _rot(v[b] ^ v[c], 7)

            g(0, 4, 8, 12, 0)
            g(1, 5, 9, 13, 2)
            g(2, 6, 10, 14, 4)
            g(3, 7, 11, 15, 6)
            g(3, 4, 9, 14, 14)
            g(2, 7, 8, 13, 12)
            g(0, 5, 10, 15, 8)
            g(1, 6, 11, 12, 10)
        for i in range(16):
            self.h[i % 8] ^= v[i]
        for i in range(8):
            self.h[i] ^= self.s[i % 4]

    def update(self, data):
        if self.buf and len(data) >= 64 - len(self.buf):
            fill = 64 - len(self.buf)
            self.buf += data[:fill]
            data = data[fill:]
            self.t = (self.t + 512) & M64
            self._compress(self.buf)
            self.buf = bytearray()
        while len(data) >= 64:
            self.t = (self.t + 512) & M64
            self._compress(data[:64])
            data = data[64:]
        if data:
            self.buf += data

    def final(self, pa=0x81, pb=0x01):
        buflen = len(self.buf) * 8
        lo = ((self.t & M32) + buflen) & M32
        hi = (self.t >> 32) & M32
        if lo < buflen:
            hi = (hi + 1) & M32
        msglen = bytes([hi >> 24, (hi >> 16) & 0xFF, (hi >> 8) & 0xFF, hi & 0xFF,
                        lo >> 24, (lo >> 16) & 0xFF, (lo >> 8) & 0xFF, lo & 0xFF])
        if buflen == 440:
            self.t = (self.t - 8) & M64
            self.update(bytes([pa]))
        else:
            if buflen < 440:
                if buflen == 0:
                    self.nullt = 1
                self.t = (self.t - (440 - buflen)) & M64
                self.update(b"\x80" + b"\x00" * (55 - len(self.buf) - 1))
            else:
                self.t = (self.t - (512 - buflen)) & M64
                self.update(b"\x80" + b"\x00" * (64 - len(self.buf) - 1))
                self.t = (self.t - 440) & M64
                self.update(b"\x00" * 55)
                self.nullt = 1
            self.update(bytes([pb]))
            self.t = (self.t - 8) & M64
        self.t = (self.t - 64) & M64
        self.update(msglen)
        return b"".join(x.to_bytes(4, "big") for x in self.h)


def blake256(data: bytes) -> bytes:
    h = Blake256()
    h.update(data)
    return h.final()


# --------------------------------------------------------------- groestl-256
# Monero's groestl.c.
# Monero's groestl.c.

AES_SBOX = bytes.fromhex(
 "637c777bf26b6fc53001672bfed7ab76ca82c97dfa5947f0add4a2af9ca472c0"
 "b7fd9326363ff7cc34a5e5f171d8311504c723c31896059a071280e2eb27b275"
 "09832c1a1b6e5aa0523bd6b329e32f8453d100ed20fcb15b6acbbe394a4c58cf"
 "d0efaafb434d338545f9027f503c9fa851a3408f929d38f5bcb6da2110fff3d2"
 "cd0c13ec5f974417c4a77e3d645d197360814fdc222a908846eeb814de5e0bdb"
 "e0323a0a4906245cc2d3ac629195e479e7c8376d8dd54ea96c56f4ea657aae08"
 "ba78252e1ca6b4c6e8dd741f4bbd8b8a703eb5664803f60e613557b986c11d9e"
 "e1f8981169d98e949b1e87e9ce5528df8ca1890dbfe6426841992d0fb054bb16")
def _gr_gmul(a,b):
    p=0
    for _ in range(8):
        if b&1: p^=a
        hi=a&0x80; a=(a<<1)&0xff
        if hi: a^=0x1b
        b>>=1
    return p
# The five multipliers Groestl's MixBytes needs, as byte tables: a lookup is a
# lot cheaper than eight rounds of shift-and-xor per byte.
G2 = bytes(_gr_gmul(v, 2) for v in range(256))
G3 = bytes(_gr_gmul(v, 3) for v in range(256))
G4 = bytes(_gr_gmul(v, 4) for v in range(256))
G5 = bytes(_gr_gmul(v, 5) for v in range(256))
G7 = bytes(_gr_gmul(v, 7) for v in range(256))
SHIFT_P=[0,1,2,3,4,5,6,7]; SHIFT_Q=[1,3,5,7,0,2,4,6]
def _gr_rnd(x, r, is_q):
    a=list(x)
    if not is_q:
        for i in range(8): a[i*8+0] ^= ((i<<4)^r)&0xff
    else:
        for i in range(8):
            for j in range(7): a[i*8+j] ^= 0xff
        for i in range(8): a[i*8+7] ^= ((i<<4)^0xff^r)&0xff
    a=[AES_SBOX[v] for v in a]
    R = SHIFT_Q if is_q else SHIFT_P
    b=[0]*64
    for i in range(8):
        for j in range(8):
            b[j*8+i] = a[((j+R[i])%8)*8+i]
    out=[0]*64
    for c in range(8):
        col=[b[c*8+j] for j in range(8)]
        for j in range(8):
            out[c*8+j] = (G2[col[j]]^G2[col[(j+1)%8]]^G3[col[(j+2)%8]]^G4[col[(j+3)%8]]^
                          G5[col[(j+4)%8]]^G3[col[(j+5)%8]]^G5[col[(j+6)%8]]^G7[col[(j+7)%8]])
    return bytes(out)
def _gr_perm(x, is_q):
    for r in range(10): x = _gr_rnd(x, r, is_q)
    return x
def _gr_compress(h,m):
    return bytes(a^b^c for a,b,c in zip(_gr_perm(bytes(x^y for x,y in zip(h,m)),False), _gr_perm(m,True), h))
def groestl256(data):
    h=bytearray(64)
    for i in range(4): h[60+i] = (256 >> (8*(3-i))) & 0xff
    n=len(data)//64
    for i in range(n): h=bytearray(_gr_compress(bytes(h), data[i*64:(i+1)*64]))
    pad=bytearray(data[n*64:])+b'\x80'
    while (len(pad)+8)%64: pad+=b'\x00'
    pad+=(n+len(pad)//64+1).to_bytes(8,'big')
    for i in range(0,len(pad),64): h=bytearray(_gr_compress(bytes(h),bytes(pad[i:i+64])))
    return bytes(a^b for a,b in zip(_gr_perm(bytes(h),False), h))[32:]


# -------------------------------------------------------------------- jh-256
# Monero's jh.c. The two constant tables are written out here rather than
# parsed from a C file at import time, so the module stands on its own.

JH256_H0 = bytes.fromhex(
    "eb98a3412c20d3eb92cdbe7b9cb245c1"
    "1c93519160d4c7fa260082d67e508a03"
    "a4239e267726b945e0fb1a48d41a9477"
    "cdb5ab26026b177a56f024420fff2fa8"
    "71a396897f2e4d751d144908f77de262"
    "277695f776248f9487d5b6574780296c"
    "5c5e272dac8e0d6c518450c657057a0f"
    "7be4d367702412ea89e3ab13d31cd769"
)

# E8_bitslice_roundconstant[42][32], as four little-endian words per row.
JH_RC = [
    [0x67f815dfa2ded572, 0x571523b70a15847b, 0xf6875a4d90d6ab81, 0x402bd1c3c54f9f4e],
    [0x9cfa455ce03a98ea, 0x9a99b26699d2c503, 0x8a53bbf2b4960266, 0x31a2db881a1456b5],
    [0xdb0e199a5c5aa303, 0x1044c1870ab23f40, 0x1d959e848019051c, 0xdccde75eadeb336f],
    [0x416bbf029213ba10, 0xd027bbf7156578dc, 0x5078aa3739812c0a, 0xd3910041d2bf1a3f],
    [0x907eccf60d5a2d42, 0xce97c0929c9f62dd, 0xac442bc70ba75c18, 0x23fcc663d665dfd1],
    [0x1ab8e09e036c6e97, 0xa8ec6c447e450521, 0xfa618e5dbb03f1ee, 0x97818394b29796fd],
    [0x2f3003db37858e4a, 0x956a9ffb2d8d672a, 0x6c69b8f88173fe8a, 0x14427fc04672c78a],
    [0xc45ec7bd8f15f4c5, 0x80bb118fa76f4475, 0xbc88e4aeb775de52, 0xf4a3a6981e00b882],
    [0x1563a3a9338ff48e, 0x89f9b7d524565faa, 0xfde05a7c20edf1b6, 0x362c42065ae9ca36],
    [0x3d98fe4e433529ce, 0xa74b9a7374f93a53, 0x86814e6f591ff5d0, 0x9f5ad8af81ad9d0e],
    [0x6a6234ee670605a7, 0x2717b96ebe280b8b, 0x3f1080c626077447, 0x7b487ec66f7ea0e0],
    [0xc0a4f84aa50a550d, 0x9ef18e979fe7e391, 0xd48d605081727686, 0x62b0e5f3415a9e7e],
    [0x7a205440ec1f9ffc, 0x84c9f4ce001ae4e3, 0xd895fa9df594d74f, 0xa554c324117e2e55],
    [0x286efebd2872df5b, 0xb2c4a50fe27ff578, 0x2ed349eeef7c8905, 0x7f5928eb85937e44],
    [0x4a3124b337695f70, 0x65e4d61df128865e, 0xe720b95104771bc7, 0x8a87d423e843fe74],
    [0xf2947692a3e8297d, 0xc1d9309b097acbdd, 0xe01bdc5bfb301b1d, 0xbf829cf24f4924da],
    [0xffbf70b431bae7a4, 0x48bcf8de0544320d, 0x39d3bb5332fcae3b, 0xa08b29e0c1c39f45],
    [0x0f09aef7fd05c9e5, 0x34f1904212347094, 0x95ed44e301b771a2, 0x4a982f4f368e3be9],
    [0x15f66ca0631d4088, 0xffaf52874b44c147, 0x30c60ae2f14abb7e, 0xe68c6eccc5b67046],
    [0x00ca4fbd56a4d5a4, 0xae183ec84b849dda, 0xadd1643045ce5773, 0x67255c1468cea6e8],
    [0x16e10ecbf28cdaa3, 0x9a99949a5806e933, 0x7b846fc220b2601f, 0x1885d1a07facced1],
    [0xd319dd8da15b5932, 0x46b4a5aac01c9a50, 0xba6b04e467633d9f, 0x7eee560bab19caf6],
    [0x742128a9ea79b11f, 0xee51363b35f7bde9, 0x76d350755aac571d, 0x01707da3fec2463a],
    [0x42d8a498afc135f7, 0x79676b9e20eced78, 0xa8db3aea15638341, 0x832c83324d3bc3fa],
    [0xf347271c1f3b40a7, 0x9a762db734f04059, 0xfd4f21d26c4e3ee7, 0xef5957dc398dfdb8],
    [0xdaeb492b490c9b8d, 0x0d70f36849d7a25b, 0x84558d7ad0ae3b7d, 0x658ef8e4f0e9a5f5],
    [0x533b1036f4a2b8a0, 0x5aec3e759e07a80c, 0x4f88e85692946891, 0x4cbcbaf8555cb05b],
    [0x7b9487f3993bbbe3, 0x5d1c6b72d6f4da75, 0x6db334dc28acae64, 0x71db28b850a5346c],
    [0x2a518d10f2e261f8, 0xfc75dd593364dbe3, 0xa23fce43f1bcac1c, 0xb043e8023cd1bb67],
    [0x75a12988ca5b0a33, 0x5c5316b44d19347f, 0x1e4d790ec3943b92, 0x3fafeeb6d7757479],
    [0x21391abef7d4a8ea, 0x5127234c097ef45c, 0xd23c32ba5324a326, 0xadd5a66d4a17a344],
    [0x08c9f2afa63e1db5, 0x563c6b91983d5983, 0x4d608672a17cf84c, 0xf6c76e08cc3ee246],
    [0x5e76bcb1b333982f, 0x2ae6c4efa566d62b, 0x36d4c1bee8b6f406, 0x6321efbc1582ee74],
    [0x69c953f40d4ec1fd, 0x26585806c45a7da7, 0x16fae0061614c17e, 0x3f9d63283daf907e],
    [0x0cd29b00e3f2c9d2, 0x300cd4b730ceaa5f, 0x9832e0f216512a74, 0x9af8cee3d830eb0d],
    [0x9279f1b57b9ec54b, 0xd36886046ee651ff, 0x316796e6574d239b, 0x05750a17f3a6e6cc],
    [0xce6c3213d98176b1, 0x62a205f88452173c, 0x47154778b3cb2bf4, 0x486a9323825446ff],
    [0x65655e4e0758df38, 0x8e5086fc897cfcf2, 0x86ca0bd0442e7031, 0x4e477830a20940f0],
    [0x8338f7d139eea065, 0xbd3a2ce437e95ef7, 0x6ff8130126b29721, 0xe7de9fefd1ed44a3],
    [0xd992257615dfa08b, 0xbe42dc12f6f7853c, 0x7eb027ab7ceca7d8, 0xdea83eaada7d8d53],
    [0xd86902bd93ce25aa, 0xf908731afd43f65a, 0xa5194a17daef5fc0, 0x6a21fd4c33664d97],
    [0x701541db3198b435, 0x9b54cdedbb0f1eea, 0x72409751a163d09a, 0xe26f4791bf9d75f6],
]


def _ss(m, cc0, cc1):
    m3 = (~m[3]) & M64
    m7 = (~m[7]) & M64
    m0 = m[0] ^ ((~m[2] & M64) & cc0)
    m4 = m[4] ^ ((~m[6] & M64) & cc1)
    t0 = cc0 ^ (m0 & m[1])
    t1 = cc1 ^ (m4 & m[5])
    m0 ^= (m[2] & m3)
    m4 ^= (m[6] & m7)
    m3 ^= ((~m[1] & M64) & m[2])
    m7 ^= ((~m[5] & M64) & m[6])
    m1 = m[1] ^ (m0 & m[2])
    m5 = m[5] ^ (m4 & m[6])
    m2 = m[2] ^ (m0 & ((~m3) & M64))
    m6 = m[6] ^ (m4 & ((~m7) & M64))
    m0 ^= (m1 | m3)
    m4 ^= (m5 | m7)
    m3 ^= (m1 & m2)
    m7 ^= (m5 & m6)
    m1 ^= (t0 & m0)
    m5 ^= (t1 & m4)
    m2 ^= t0
    m6 ^= t1
    return [m0 & M64, m1 & M64, m2 & M64, m3 & M64, m4 & M64, m5 & M64, m6 & M64, m7 & M64]

def _l(m):
    m4 = m[4] ^ m[1]
    m5 = m[5] ^ m[2]
    m6 = m[6] ^ m[0] ^ m[3]
    m7 = m[7] ^ m[0]
    m0 = m[0] ^ m5
    m1 = m[1] ^ m6
    m2 = m[2] ^ m4 ^ m7
    m3 = m[3] ^ m4
    return [m0 & M64, m1 & M64, m2 & M64, m3 & M64, m4 & M64, m5 & M64, m6 & M64, m7 & M64]

SWAPS = [1,2,4,8,16,32]
def _swap(v, n):
    if n==1:  return (((v & 0x5555555555555555)<<1) | ((v & 0xaaaaaaaaaaaaaaaa)>>1)) & M64
    if n==2:  return (((v & 0x3333333333333333)<<2) | ((v & 0xcccccccccccccccc)>>2)) & M64
    if n==4:  return (((v & 0x0f0f0f0f0f0f0f0f)<<4) | ((v & 0xf0f0f0f0f0f0f0f0)>>4)) & M64
    if n==8:  return (((v & 0x00ff00ff00ff00ff)<<8) | ((v & 0xff00ff00ff00ff00)>>8)) & M64
    if n==16: return (((v & 0x0000ffff0000ffff)<<16) | ((v & 0xffff0000ffff0000)>>16)) & M64
    return ((v<<32) | (v>>32)) & M64

def _e8(x):
    for rn in range(0,42,7):
        for k in range(7):
            rc = JH_RC[rn+k]
            for i in range(2):
                m = [x[0][i],x[2][i],x[4][i],x[6][i],x[1][i],x[3][i],x[5][i],x[7][i]]
                m = _ss(m, rc[i], rc[i+2])
                m = _l(m)
                x[0][i],x[2][i],x[4][i],x[6][i],x[1][i],x[3][i],x[5][i],x[7][i] = m
                if k < 6:
                    for j in (1,3,5,7):
                        x[j][i] = _swap(x[j][i], SWAPS[k])
        for j in (1,3,5,7):
            x[j][0], x[j][1] = x[j][1], x[j][0]

def jh256(data):
    x = [[int.from_bytes(JH256_H0[16*i+8*j:16*i+8*j+8],'little') for j in range(2)] for i in range(8)]
    bits = len(data)*8
    def f8(block):
        for i in range(4):
            for j in range(2):
                x[i][j] ^= int.from_bytes(block[8*(2*i+j):8*(2*i+j)+8],'little')
        _e8(x)
        for i in range(4,8):
            for j in range(2):
                idx = 2*(i-4)+j
                x[i][j] ^= int.from_bytes(block[8*idx:8*idx+8],'little')
    full = len(data)//64
    for i in range(full): f8(data[i*64:(i+1)*64])
    rest = bytearray(data[full*64:])
    if len(rest)==0:
        block = bytearray(64); block[0]=0x80
        block[56:64] = bits.to_bytes(8,'big')
        f8(bytes(block))
    else:
        rest += b'\x00'*(64-len(rest))
        block = bytearray(rest)
        block[len(data)%64] |= 0x80
        f8(bytes(block))
        block = bytearray(64)
        block[56:64] = bits.to_bytes(8,'big')
        f8(bytes(block))
    out = b''.join(x[i][j].to_bytes(8,'little') for i in range(6,8) for j in range(2))
    return out


# ----------------------------------------------------------------- skein-512
# Monero's skein.c. skein_hash(256, ...) is Skein-512 truncated to 256 bits
# because SKEIN_256_NIST_MAX_HASHBITS is 0 in that file; this is that variant.
# Monero's skein.c. skein_hash(256, ...) is Skein-512 truncated to 256 bits
# because SKEIN_256_NIST_MAX_HASHBITS is 0 in that file; this is that variant.


IV = [0xFC9DA860D048B449, 0x2FCA66479FA7D833, 0xB33BC3896656840F, 0x6A54E920FDE8DA69]
C240 = 0x1BD11BDAA9FC1A22
SKEIN_ROT = [(14,16),(52,57),(23,40),(5,37),(25,33),(46,12),(58,22),(32,32)]
PERM = (0,3,2,1)
def rotl(v,n): return ((v<<n)|(v>>(64-n)))&M64
def threefish256(block, key, tweak):
    ks = list(key) + [C240 ^ key[0]^key[1]^key[2]^key[3]]
    ts = [tweak[0], tweak[1], tweak[0]^tweak[1]]
    x = [(block[0]+ks[0])&M64,
         (block[1]+ks[1]+ts[0])&M64,
         (block[2]+ks[2]+ts[1])&M64,
         (block[3]+ks[3])&M64]
    for d in range(72):
        r0, r1 = SKEIN_ROT[d % 8]
        x[0] = (x[0]+x[1])&M64; x[1] = rotl(x[1], r0) ^ x[0]
        x[2] = (x[2]+x[3])&M64; x[3] = rotl(x[3], r1) ^ x[2]
        x = [x[i] for i in PERM]
        if (d+1) % 4 == 0:
            R = (d+1)//4 - 1
            s = R+1
            x[0] = (x[0] + ks[s % 5]) & M64
            x[1] = (x[1] + ks[(s+1) % 5] + ts[s % 3]) & M64
            x[2] = (x[2] + ks[(s+2) % 5] + ts[(s+1) % 3]) & M64
            x[3] = (x[3] + ks[(s+3) % 5] + s) & M64
    return x
def ubi(chain, data, typ):
    total = len(data)
    blocks = max(1, (total + 31)//32)
    pos = 0
    for b in range(blocks):
        raw = data[b*32:(b+1)*32]
        pos += len(raw)
        chunk = raw + b'\x00'*(32-len(raw))
        words = [int.from_bytes(chunk[8*i:8*i+8],'little') for i in range(4)]
        flags = (typ << 56) | (1<<62 if b==0 else 0) | (1<<63 if b==blocks-1 else 0)
        ct = threefish256(words, chain, (pos & M64, flags))
        chain = [a^b for a,b in zip(ct, words)]
    return chain
def skein256(data):
    chain = ubi(list(IV), data, 48)
    out = ubi(chain, (0).to_bytes(8,'little'), 63)
    return b''.join(w.to_bytes(8,'little') for w in out)


# ---- Skein-512 with 256-bit output (what monero's skein_hash(256,...) actually does:
# SKEIN_256_NIST_MAX_HASHBITS is 0, so Init() routes 256 to the 512-bit context) ----
IV512_256 = [0xCCD044A12FDB3E13, 0xE83590301A79A9EB, 0x55AEA0614F816E6F, 0x2A2767A4AE9B94DB,
             0xEC06025E74DD7683, 0xE7A436CDC4746251, 0xC36FBAF9393AD185, 0x3EEDBA1833EDFC13]
S512 = [(46,36,19,37),(33,27,14,42),(17,49,36,39),(44,9,54,56),
        (39,30,34,24),(13,50,10,17),(25,29,39,43),(8,35,56,22)]
PERM512 = (2,1,4,7,6,5,0,3)

def threefish512(block, key, tweak):
    M=M64
    k8=C240
    for k in key: k8^=k
    ks=list(key)+[k8]
    t0,t1=tweak
    ts=[t0,t1,t0^t1]
    x=[(block[i]+ks[i])&M for i in range(8)]
    x[5]=(x[5]+ts[0])&M; x[6]=(x[6]+ts[1])&M
    for d in range(72):
        r0,r1,r2,r3=S512[d%8]
        x[0]=(x[0]+x[1])&M; x[1]=rotl(x[1],r0)^x[0]
        x[2]=(x[2]+x[3])&M; x[3]=rotl(x[3],r1)^x[2]
        x[4]=(x[4]+x[5])&M; x[5]=rotl(x[5],r2)^x[4]
        x[6]=(x[6]+x[7])&M; x[7]=rotl(x[7],r3)^x[6]
        x=[x[i] for i in PERM512]
        if (d+1)%4==0:
            s=(d+1)//4
            for i in range(8): x[i]=(x[i]+ks[(s+i)%9])&M
            x[5]=(x[5]+ts[s%3])&M
            x[6]=(x[6]+ts[(s+1)%3])&M
            x[7]=(x[7]+s)&M
    return x

def ubi512(chain, msg, blktype, first=True):
    BS=64
    blocks = max(1, (len(msg)+BS-1)//BS)
    pos = 0
    for i in range(blocks):
        raw = msg[i*BS:(i+1)*BS]
        chunk = raw + b"\x00"*(BS-len(raw))
        pos += len(raw)
        flags = (blktype<<56)
        if i==0 and first: flags |= 1<<62
        if i==blocks-1: flags |= 1<<63
        w=[int.from_bytes(chunk[j*8:j*8+8],'little') for j in range(8)]
        ct=threefish512(w, chain, (pos, flags))
        chain=[ct[j]^w[j] for j in range(8)]
    return chain

def skein512_256(msg):
    chain=ubi512(list(IV512_256), msg, 48)
    out=ubi512(chain, b"\x00"*8, 63)
    return b"".join(w.to_bytes(8,'little') for w in out)[:32]


# ------------------------------------------------------------- the AES rounds
# aesb.c: a full AES round (SubBytes, ShiftRows, MixColumns, AddRoundKey) with the
# key schedule oaes_key_import_data builds. aes_encrypt is here only so the round
# function can be checked against the FIPS-197 vectors.
SBOX = bytes.fromhex(
    "637c777bf26b6fc53001672bfed7ab76ca82c97dfa5947f0add4a2af9ca472c0"
    "b7fd9326363ff7cc34a5e5f171d8311504c723c31896059a071280e2eb27b275"
    "09832c1a1b6e5aa0523bd6b329e32f8453d100ed20fcb15b6acbbe394a4c58cf"
    "d0efaafb434d338545f9027f503c9fa851a3408f929d38f5bcb6da2110fff3d2"
    "cd0c13ec5f974417c4a77e3d645d197360814fdc222a908846eeb814de5e0bdb"
    "e0323a0a4906245cc2d3ac629195e479e7c8376d8dd54ea96c56f4ea657aae08"
    "ba78252e1ca6b4c6e8dd741f4bbd8b8a703eb5664803f60e613557b986c11d9e"
    "e1f8981169d98e949b1e87e9ce5528df8ca1890dbfe6426841992d0fb054bb16")


def _xtime(b):
    b <<= 1
    return (b ^ 0x11b) & 0xff if b & 0x100 else b


# per-byte MixColumns via multiplication tables
MUL2 = bytes(_xtime(i) for i in range(256))
MUL3 = bytes(_xtime(i) ^ i for i in range(256))


def _tables():
    """The four T tables an AES round can be done with: SubBytes, ShiftRows and
    MixColumns folded into one lookup per input byte."""
    t0, t1, t2, t3 = [], [], [], []
    for x in range(256):
        s0 = SBOX[x]
        s2 = MUL2[s0]
        s3 = MUL3[s0]
        t0.append((s2 << 24) | (s0 << 16) | (s0 << 8) | s3)
        t1.append((s3 << 24) | (s2 << 16) | (s0 << 8) | s0)
        t2.append((s0 << 24) | (s3 << 16) | (s2 << 8) | s0)
        t3.append((s0 << 24) | (s0 << 16) | (s3 << 8) | s2)
    return t0, t1, t2, t3


T0, T1, T2, T3 = _tables()


def aes_round(state, rk):
    """One AES round: SubBytes, ShiftRows, MixColumns, AddRoundKey.

    state and rk are 16 bytes, column-major as AES defines them, read as four
    big-endian words the way aesb.c's state_in does."""
    b0 = int.from_bytes(state[0:4], 'big')
    b1 = int.from_bytes(state[4:8], 'big')
    b2 = int.from_bytes(state[8:12], 'big')
    b3 = int.from_bytes(state[12:16], 'big')
    k0 = int.from_bytes(rk[0:4], 'big')
    k1 = int.from_bytes(rk[4:8], 'big')
    k2 = int.from_bytes(rk[8:12], 'big')
    k3 = int.from_bytes(rk[12:16], 'big')
    r0 = T0[b0 >> 24] ^ T1[(b1 >> 16) & 0xFF] ^ T2[(b2 >> 8) & 0xFF] ^ T3[b3 & 0xFF] ^ k0
    r1 = T0[b1 >> 24] ^ T1[(b2 >> 16) & 0xFF] ^ T2[(b3 >> 8) & 0xFF] ^ T3[b0 & 0xFF] ^ k1
    r2 = T0[b2 >> 24] ^ T1[(b3 >> 16) & 0xFF] ^ T2[(b0 >> 8) & 0xFF] ^ T3[b1 & 0xFF] ^ k2
    r3 = T0[b3 >> 24] ^ T1[(b0 >> 16) & 0xFF] ^ T2[(b1 >> 8) & 0xFF] ^ T3[b2 & 0xFF] ^ k3
    return (r0.to_bytes(4, 'big') + r1.to_bytes(4, 'big')
            + r2.to_bytes(4, 'big') + r3.to_bytes(4, 'big'))


RCON = [0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1b, 0x36, 0x6c, 0xd8, 0xab, 0x4d]


def expand_key(key):
    """AES key schedule as oaes_key_import_data does it: 16 -> 176, 24 -> 208,
    32 -> 240 bytes of round-key material."""
    nk = len(key) // 4
    nr = nk + 6
    w = [list(key[4 * i:4 * i + 4]) for i in range(nk)]
    for i in range(nk, 4 * (nr + 1)):
        t = list(w[i - 1])
        if i % nk == 0:
            t = t[1:] + t[:1]
            t = [SBOX[b] for b in t]
            t[0] ^= RCON[i // nk - 1]
        elif nk > 6 and i % nk == 4:
            t = [SBOX[b] for b in t]
        w.append([w[i - nk][j] ^ t[j] for j in range(4)])
    return bytes(b for word in w for b in word)


def aes_encrypt(block, key):
    """Real AES encryption - used only to validate the round function."""
    rk = expand_key(key)
    nr = len(key) // 4 + 6
    s = bytes(a ^ b for a, b in zip(block, rk[0:16]))
    for r in range(1, nr):
        s = aes_round(s, rk[16 * r:16 * r + 16])
    # final round: no MixColumns
    t = [SBOX[s[i]] for i in range(16)]
    t = [t[4 * ((c + r) % 4) + r] for c in range(4) for r in range(4)]
    return bytes(t[i] ^ rk[16 * nr + i] for i in range(16))


def _round_keys(rk):
    """The ten 16-byte round keys aesb_pseudo_round walks, sliced once."""
    return [rk[16 * r:16 * r + 16] for r in range(10)]


def _pseudo_round(block, rks):
    """aesb_pseudo_round: ten AES rounds, one per round key, no final special case."""
    for k in rks:
        block = aes_round(block, k)
    return block


def _single_round(block, key16):
    """aesb_single_round: one AES round keyed directly by the 16-byte argument."""
    return aes_round(block, key16)


def _e2i(a):
    """Monero's scratchpad index: the first eight bytes as a little-endian word,
    divided by the block size and masked to the scratchpad."""
    return ((int.from_bytes(a[0:8], 'little') // AES_BLOCK) & (MEMORY // AES_BLOCK - 1)) * AES_BLOCK


def _mul(c1, c2):
    """The 128-bit multiply that keeps the two halves of the product."""
    a0 = int.from_bytes(c1[0:8], 'little')
    b0 = int.from_bytes(c2[0:8], 'little')
    p = a0 * b0
    return ((p >> 64) & M64).to_bytes(8, 'little') + (p & M64).to_bytes(8, 'little')


def _sum_half(a1, d):
    """Block-wise add of the two 64-bit halves, wrapping."""
    x0 = (int.from_bytes(a1[0:8], 'little') + int.from_bytes(d[0:8], 'little')) & M64
    x1 = (int.from_bytes(a1[8:16], 'little') + int.from_bytes(d[8:16], 'little')) & M64
    return x0.to_bytes(8, 'little') + x1.to_bytes(8, 'little')



# ------------------------------------------------------- cn_slow_hash, variant 0
# Monero's portable fallback path, in its own order: one keccak pass over the
# input for the initial state, a 2 MB scratchpad filled by AES pseudo rounds,
# ITER/2 passes of the two-iteration inner loop, a second AES pass that folds the
# scratchpad back in, one keccak permutation, then the finalizer the first byte of
# the state picks.
CN_EXTRA_HASHES = (blake256, groestl256, jh256, skein512_256)


def cn_slow_hash(data: bytes) -> bytes:
    """CryptoNight v0: the hash Monero's wallet applies to a passphrase."""
    if not isinstance(data, (bytes, bytearray)):
        raise TypeError("cn_slow_hash takes bytes")
    data = bytes(data)

    state = keccak_state(data)
    text = bytearray(state[64:192])
    rks = _round_keys(expand_key(state[0:32]))
    ls = bytearray(MEMORY)
    for i in range(MEMORY // INIT_SIZE_BYTE):
        for j in range(INIT_SIZE_BLK):
            off = AES_BLOCK * j
            text[off:off + AES_BLOCK] = _pseudo_round(bytes(text[off:off + AES_BLOCK]), rks)
        ls[i * INIT_SIZE_BYTE:(i + 1) * INIT_SIZE_BYTE] = text

    a = bytes(x ^ y for x, y in zip(state[0:16], state[32:48]))
    b = bytes(x ^ y for x, y in zip(state[16:32], state[48:64]))

    for _ in range(ITER // 2):
        j = _e2i(a)
        c1 = _single_round(bytes(ls[j:j + AES_BLOCK]), a)
        ls[j:j + AES_BLOCK] = bytes(x ^ y for x, y in zip(c1, b))

        j = _e2i(c1)
        c2 = bytes(ls[j:j + AES_BLOCK])
        a1 = a
        d = _mul(c1, c2)
        a1 = _sum_half(a1, d)
        a1, c2 = c2, a1
        a1 = bytes(x ^ y for x, y in zip(a1, c2))
        ls[j:j + AES_BLOCK] = c2
        b = c1
        a = a1

    text = bytearray(state[64:192])
    rks = _round_keys(expand_key(state[32:64]))
    for i in range(MEMORY // INIT_SIZE_BYTE):
        for j in range(INIT_SIZE_BLK):
            off = AES_BLOCK * j
            base = i * INIT_SIZE_BYTE + off
            blk = bytes(x ^ y for x, y in zip(text[off:off + AES_BLOCK], ls[base:base + AES_BLOCK]))
            text[off:off + AES_BLOCK] = _pseudo_round(blk, rks)

    st = bytearray(state)
    st[64:192] = text
    lanes = [int.from_bytes(st[i * 8:i * 8 + 8], 'little') for i in range(25)]
    keccak_f(lanes)
    final_state = b''.join(v.to_bytes(8, 'little') for v in lanes)
    return CN_EXTRA_HASHES[final_state[0] & 3](final_state)


def main(argv=None):
    ap = argparse.ArgumentParser(description="CryptoNight v0 (cn_slow_hash), pure Python.")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--hex", help="input bytes as hex (the vector format's data field)")
    g.add_argument("--text", help="input as text, UTF-8 encoded")
    g.add_argument("--self-check", action="store_true",
                   help="check keccak, AES and skein against published constants")
    args = ap.parse_args(argv)

    if args.self_check:
        problems = []
        if keccak_state(b"")[:32].hex() != (
                "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470"):
            problems.append("keccak-256 of the empty string")
        if aes_encrypt(bytes.fromhex("00112233445566778899aabbccddeeff"),
                       bytes.fromhex("000102030405060708090a0b0c0d0e0f"
                                     "101112131415161718191a1b1c1d1e1f")).hex() != (
                "8ea2b7ca516745bfeafc49904b496089"):
            problems.append("AES-256, FIPS-197 C.3")
        if skein512_256(b"").hex() != (
                "39ccc4554a8b31853b9de7a1fe638a24cce6b35a55f2431009e18780335d2621"):
            problems.append("skein-512-256 of the empty string")
        if problems:
            print("self-check FAILED: " + ", ".join(problems), file=sys.stderr)
            return 1
        print("self-check ok")
        return 0

    payload = bytes.fromhex(args.hex) if args.hex is not None else args.text.encode()
    print(cn_slow_hash(payload).hex())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
