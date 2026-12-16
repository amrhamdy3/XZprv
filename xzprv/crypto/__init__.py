# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The signature-scheme seam: where a wallet's signing scheme plugs in.

This package holds no cryptography. It holds the interface, the registry and
the refusal. Key derivation, signing and verification stay with a native wallet
engine (see ``docs/architecture.md``), and a scheme a network does not accept is
refused here instead of being attempted later and thrown away by the network.

Why the refusal is code and not a sentence in a README: Monero mainnet accepts
Ed25519 signatures and rejects a post-quantum signature, so a wallet that
offered one would build a transaction the chain discards. ``require`` makes that
a refusal a caller cannot forget, and every scheme carries the source its status
came from, so the status can be rechecked rather than believed.

The plug-in point is ``plug_in_point()``. A post-quantum signature does not
arrive as a wallet feature: it arrives as a consensus change plus an address
format that carries the new keys, and both are research in
monero-project/research-lab issue 167, which has no dates.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..models import Asset

STATUS_ACCEPTED = "accepted-by-network"
STATUS_RESEARCH = "research-only"
STATUSES = (STATUS_ACCEPTED, STATUS_RESEARCH)

# No scheme prefix, on purpose: this package addresses nothing but loopback, and
# tests/test_security_boundaries.py fails the build if a non-loopback URL appears
# in it. The same rule is why xzprv/support.py carries its sources bare.
RESEARCH_SOURCE = "github.com/monero-project/research-lab/issues/167"


class SchemeUnavailable(RuntimeError):
    """A scheme that cannot be used on the network it was asked about."""


@dataclass(frozen=True)
class SignatureScheme:
    """One signature scheme, and where its status comes from.

    ``networks`` is the set of networks whose rules actually verify this scheme
    today. A research scheme has none: that empty tuple is the claim, and the
    test suite holds every research entry to it.
    """

    scheme_id: str
    name: str
    status: str
    networks: tuple[Asset, ...]
    source: str
    note: str

    @property
    def accepted(self) -> bool:
        return self.status == STATUS_ACCEPTED

    def as_dict(self) -> dict:
        return {
            "scheme_id": self.scheme_id,
            "name": self.name,
            "status": self.status,
            "networks": [asset.value for asset in self.networks],
            "source": self.source,
            "note": self.note,
        }


ED25519 = SignatureScheme(
    scheme_id="ed25519",
    name="Ed25519 (the curve Monero's spend authorisation uses)",
    status=STATUS_ACCEPTED,
    networks=(Asset.XMR,),
    source="monero-project/monero, src/crypto: spend keys are Ed25519 keys and the "
    "ring signatures (MLSAG, CLSAG) are built on that curve",
    note="The only scheme Monero mainnet verifies today. Every spend this build "
    "could describe would be authorised by it.",
)

ML_DSA_65 = SignatureScheme(
    scheme_id="ml-dsa-65",
    name="ML-DSA-65 (FIPS 204)",
    status=STATUS_RESEARCH,
    networks=(),
    source=RESEARCH_SOURCE,
    note="Implemented in the xzprv-pq prototype as the post-quantum half of a "
    "hybrid signature, and accepted by no Monero network: a transaction carrying "
    "it is rejected as invalid.",
)

SPHINCS_PLUS = SignatureScheme(
    scheme_id="sphincs+",
    name="SPHINCS+ (hash-based)",
    status=STATUS_RESEARCH,
    networks=(),
    source=RESEARCH_SOURCE,
    note="The spend-authorisation signature in the protocol sketched in issue 167, "
    "proven inside a zk-STARK rather than published on chain. Research only, with "
    "no dates and no implementation here.",
)

_SCHEMES: tuple[SignatureScheme, ...] = (ED25519, ML_DSA_65, SPHINCS_PLUS)
SCHEMES = {scheme.scheme_id: scheme for scheme in _SCHEMES}


def all_schemes() -> tuple[SignatureScheme, ...]:
    """Every scheme this build knows about, accepted or not."""

    return _SCHEMES


def accepted_by(asset: Asset) -> SignatureScheme:
    """The scheme a network verifies today. Raises when this build knows of none."""

    for scheme in _SCHEMES:
        if scheme.accepted and asset in scheme.networks:
            return scheme
    raise SchemeUnavailable(
        f"no signature scheme in this build is accepted by {asset.value}; this build "
        "models Monero only, and it does not guess what another network's spend "
        "authorisation requires"
    )


def require(scheme_id: str, asset: Asset) -> SignatureScheme:
    """The scheme, if this network accepts it today. Otherwise a refusal.

    The message names the status and the source rather than saying "unsupported",
    because the caller's next question is always "since when, and who says".
    """

    scheme = SCHEMES.get(scheme_id)
    if scheme is None:
        raise SchemeUnavailable(
            f"unknown signature scheme {scheme_id!r}; this build knows "
            f"{', '.join(sorted(SCHEMES))}"
        )
    if not scheme.accepted or asset not in scheme.networks:
        raise SchemeUnavailable(
            f"{scheme.name} is {scheme.status} and cannot be used on {asset.value}: "
            f"{scheme.note} Source: {scheme.source}"
        )
    return scheme


def refusal(scheme_id: str, asset: Asset) -> str | None:
    """Why the scheme cannot be used, or None when it can."""

    try:
        require(scheme_id, asset)
    except SchemeUnavailable as exc:
        return str(exc)
    return None


def plug_in_point() -> dict:
    """What a future scheme has to arrive with, so "ready for the roadmap" is checkable."""

    return {
        "summary": "a consensus change and an address format that carries the new keys; "
        "both are research with no dates",
        "source": RESEARCH_SOURCE,
        "chain_side": [
            "consensus rules that verify the new signature",
            "an address format that carries the new public keys",
            "a migration path for wallets that already hold coins, which a wallet "
            "cannot do on its own",
        ],
        "wallet_side": "implement this module's SignatureScheme for the scheme, add it "
        "to SCHEMES, and set its status to accepted-by-network only once a network "
        "verifies it",
        "refused_today": [
            scheme.scheme_id for scheme in _SCHEMES if not scheme.accepted
        ],
    }


def describe() -> tuple[str, ...]:
    """Plain lines for the console and the command line. No crypto, no network."""

    accepted = accepted_by(Asset.XMR)
    refused = [scheme for scheme in _SCHEMES if not scheme.accepted]
    point = plug_in_point()
    return (
        f"signature scheme on Monero mainnet: {accepted.name}",
        f"post-quantum signatures: refused. {len(refused)} scheme(s) on file "
        f"({', '.join(scheme.scheme_id for scheme in refused)}), none accepted by a network",
        f"plug-in point: {point['summary']}",
        f"source for the post-quantum status: {point['source']}",
    )

# --- the caller, folded in from the old xzprv/signing.py ---------------------
#
# The registry above answers "which scheme does a network verify". This is the
# one call the rest of the wallet makes, and it holds the checks a caller would
# otherwise have to remember: the signature is the size the scheme declares, and
# it verifies under the public key it was handed. A scheme that fails either
# check is refused here rather than producing a transaction later.


class SchemeError(Exception):
    """A scheme that cannot be used here, or a signature that did not check out."""


@dataclass(frozen=True)
class Authorised:
    """What the caller gets back: which scheme, over what, and the signature."""

    scheme_id: str
    message_bytes: int
    signature: bytes

    def as_dict(self) -> dict:
        return {
            "scheme_id": self.scheme_id,
            "message_bytes": self.message_bytes,
            "signature_bytes": len(self.signature),
        }


def authorise(scheme, message: bytes, secret_key: bytes, public_key: bytes) -> Authorised:
    """Sign ``message`` through whichever scheme is plugged in, and check it.

    ``scheme`` is any object with ``scheme_id``, ``name``, ``signature_bytes``,
    ``sign`` and ``verify``: a native library's binding, a pure-Python prototype
    or a test double all fit, and this module imports no cryptography library.
    """

    for attr in ("scheme_id", "name", "signature_bytes", "sign", "verify"):
        if not hasattr(scheme, attr):
            raise SchemeError(
                "a signature scheme provides scheme_id, name, signature_bytes, sign "
                f"and verify; {type(scheme).__name__} does not"
            )
    if not isinstance(message, (bytes, bytearray)):
        raise SchemeError("the message is bytes")
    if not isinstance(secret_key, (bytes, bytearray)):
        raise SchemeError("the secret key is bytes")
    if not isinstance(public_key, (bytes, bytearray)):
        raise SchemeError("the public key is bytes")

    try:
        signature = scheme.sign(bytes(message), bytes(secret_key))
    except Exception as exc:
        raise SchemeError(f"{scheme.scheme_id} could not sign: {exc}") from exc
    if not isinstance(signature, (bytes, bytearray)):
        raise SchemeError(f"{scheme.scheme_id} returned a signature that is not bytes")
    signature = bytes(signature)
    if len(signature) != scheme.signature_bytes:
        raise SchemeError(
            f"{scheme.scheme_id} declares {scheme.signature_bytes}-byte signatures and "
            f"returned {len(signature)}"
        )
    try:
        verified = scheme.verify(bytes(message), signature, bytes(public_key))
    except Exception as exc:
        raise SchemeError(f"{scheme.scheme_id} could not verify: {exc}") from exc
    if verified is not True:
        raise SchemeError(
            f"{scheme.scheme_id} produced a signature that does not verify under the "
            "public key it was handed"
        )
    return Authorised(
        scheme_id=scheme.scheme_id,
        message_bytes=len(bytes(message)),
        signature=signature,
    )
