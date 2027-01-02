# The signature seam

`xzprv/crypto/__init__.py` is the one place a spend-authorisation scheme plugs in. It
defines the interface, the refusal, and the single call the rest of the wallet
makes. It holds no cryptography: a scheme brings its own implementation.

Status: this is a seam, not a feature. The Python layer signs no transaction and
builds none; `xzprv send` signs through the engine, which does it inside its own
process. The only chain traffic the build has is reading the chain tip and block
hashes from a node the caller names, for the restore check (`docs/restore-claim.md`).

## 1. Why a seam, and not a scheme

Monero mainnet authorises a spend with Ed25519: the spend keys are Ed25519 keys
and the ring signatures (MLSAG, CLSAG) are built on that curve. A transaction
carrying a post-quantum signature is not a valid Monero transaction, so a wallet
that offered one today would build something the network discards. The
post-quantum protocol is research, in monero-project/research-lab issue 167, and
it carries no dates.

What a wallet can do now is keep the choice in one named place, so the day a
network verifies another scheme is a change to one module and not a rewrite of
the spend path. That is what "ready for the roadmap" means here, and it is
checkable rather than a sentence in a README.

## 2. The interface

```python
class SignatureScheme(Protocol):
    scheme_id: str          # "ed25519", "ml-dsa-65", whatever the scheme is
    name: str               # what a person reads
    signature_bytes: int    # the size this scheme produces

    def sign(self, message: bytes, secret_key: bytes) -> bytes: ...
    def verify(self, message: bytes, signature: bytes, public_key: bytes) -> bool: ...
```

It is a protocol, not a base class: a native library's binding, a pure-Python
prototype and a test double all satisfy it as they are, without inheriting from
anything in this repository.

## 3. The one call

```python
from xzprv import crypto

result = crypto.authorise(scheme, message, secret_key, public_key)
result.scheme_id     # which scheme signed
result.signature     # exactly scheme.signature_bytes long
```

`authorise` holds the checks a caller would otherwise have to remember, and
refuses here instead of producing a transaction later:

- the object really is a scheme (it has the five members the interface names);
- the message and the keys are bytes;
- the signature is the size the scheme declares;
- the signature verifies under the public key that was handed over, with `True`
  as the only acceptance (a truthy `1` is a refusal, and so is an exception).

It authorises nothing on any network. It signs bytes with the scheme it is given
and checks the result.

## 4. The refusal

`crypto.require(scheme_id, Asset.XMR)` returns the scheme when Monero mainnet
verifies it today, and otherwise raises `SchemeUnavailable` naming the scheme,
the consequence and the source:

> ML-DSA-65 (FIPS 204) is research-only and cannot be used on XMR: Implemented in
> the xzprv-pq prototype as the post-quantum half of a hybrid signature, and
> accepted by no Monero network: a transaction carrying it is rejected as
> invalid. Source: github.com/monero-project/research-lab/issues/167

That is the message the code produces for `crypto.require("ml-dsa-65", Asset.XMR)`,
word for word; the consequence and the source are the scheme's own fields, not a
string written twice.

## 5. Plugging a scheme in

1. Implement `sign` and `verify` over the scheme's own library, and declare
   `scheme_id`, `name` and `signature_bytes`.
2. Pass it to `crypto.authorise`. The caller does not change; nothing else in
   the wallet needs to know which scheme it is.
3. Keep `crypto.require` in front of anything that would reach a network, and
   change what `crypto.accepted_by` reports for an asset only when a network
   actually verifies the new scheme.

What has to happen outside this repository before step 3 can change:

- a consensus change that verifies the new signature;
- an address format that carries the new public keys;
- a migration path for wallets that already hold coins, which a wallet cannot do
  on its own.

None of the three exists, and issue 167 gives no dates for any of them.

## 6. The stub

`tests/test_signing.py` defines `MacStub`, HMAC-SHA256 wearing the interface,
and `TruncatedStub`, a second one with another identifier and another
signature size. They are test doubles, not cryptography: the verifying key is the
signing key, so anyone who can check a signature can make one, and a stub proves
nothing about who signed.

They exist for one test that matters: `tests/test_signing.py` runs the same
caller over both, unchanged, and the reports differ only in what each scheme
declares. That is what "the rest of the code does not care which scheme is
behind it" looks like when it is a test rather than a claim.

## 7. What the tests hold

`tests/test_signing.py`, the caller kept from the folded module: one caller over
two schemes returns each scheme's identifier and signature size, an object
without the interface is refused, and a signature that does not verify is
refused. The rest of the seam's tests live in `tests/test_crypto_seam.py`: ed25519
is accepted, a post-quantum scheme is refused with the consequence and the
source, and the module holds no cryptography import. The network-address half of
that claim is held by `tests/test_security_boundaries.py`, which scans every
module in `xzprv/` for one.
