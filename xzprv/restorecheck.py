# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Checking a restored wallet against what the sealed backup said it held.

The sealed container in ``xzprv.backup`` protects a backup from being read. It
says nothing about what is inside. This module is the other half: a container
that carries a restore claim (``xzprv.backup.claim``) is opened, the claim is
read out of the authenticated plaintext, and the claim is checked against two
things it does not control - the chain, and a wallet restored from the same
bytes.

The rule the checks follow is the one the acceptance harness already follows: a
restore is not accepted because the wallet agrees with itself. It is accepted
when the restored wallet returns what the claim says, and the claim's receipts
are anchored in blocks the chain shows at the heights the claim names.

What this proves, and what it does not, in the same breath:

- it proves the container was sealed to this key by someone who held the wallet,
  and that the statement inside it is the one that was sealed (any change to it
  breaks the container);
- it proves the restored wallet derives the claimed addresses and reports the
  claimed receipts, and that those receipts sit in blocks the chain shows at the
  claimed heights with the claimed hash;
- it does not prove the amounts on a mature chain, because amounts there are
  encrypted to the wallet's keys and a daemon cannot read them. Every amount
  says where it came from, and the report repeats that;
- it does not prove when the container was sealed. A height and a block hash
  prove the statement is about that block; nothing here proves it was written
  then, and a sealer can write a claim about an old block today;
- it does not prove the wallet held nothing else. Only the claim's own addresses
  are checked, and a sealer who left a funded address out left it out. The one
  guard against that is the check that the restored wallet reports no balance
  outside the claim.

Nothing here signs, spends or talks to a network. A chain is handed to it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Protocol, Sequence

from .backup import claim as claim_module
from .backup import container as container_module
from .backup import hybrid
from .backup.errors import BackupError
from .errors import XzprvError

PASS = "pass"
FAIL = "fail"

# Every check says what it proves, and the catalogue is the list. The test suite
# fails if a check runs without a sentence here or a sentence outlives its check,
# the same rule the acceptance harness holds.
CHECK_MEANINGS: dict[str, str] = {
    "container_authenticates": (
        "the container opens under this key and nothing in it was altered; "
        "a claim is only worth checking when the bytes around it are the bytes that were sealed"
    ),
    "claim_present": (
        "the container carries a restore claim; a container that carries none is reported as such "
        "rather than treated as a claim that happens to be empty"
    ),
    "claim_well_formed": (
        "the claim parses as a version 1 or version 2 claim: known network, whole-number amounts, no "
        "address or output listed twice, no receipt newer than the block it is anchored to, and - in "
        "version 2 - a protocol generation per receipt that this build knows"
    ),
    "network_agrees": (
        "the claim, the chain and the restored wallet all name the same network, so nothing is "
        "compared across chains"
    ),
    "anchor_block_is_on_chain": (
        "the chain shows a block at the height the claim is anchored to; a claim about a height this "
        "chain does not have is not a claim about this chain"
    ),
    "anchor_hash_matches": (
        "the hash the chain reports at that height is the hash the claim names, so the claim is about "
        "a block that exists here and not about a height someone picked"
    ),
    "addresses_recovered": (
        "the restored wallet derives every address the claim lists, at the index the claim gives it"
    ),
    "outputs_recovered": (
        "the restored wallet reports every receipt the claim lists, with the same transaction, index, "
        "height and amount, inside the same protocol generation: a claim and a restore that name "
        "different generations are refused rather than compared"
    ),
    "receipts_are_anchored": (
        "each claimed receipt's transaction is in the block the chain shows at the height the claim "
        "gives it, so the receipt is a chain fact and not only a wallet's memory"
    ),
    "restored_balances_match_claim": (
        "the restored wallet's balance behind each claimed address is the sum the claim lists for it"
    ),
    "no_unclaimed_balance": (
        "the restored wallet reports no balance outside the claim, so a claim that leaves a funded "
        "address out is a failed check rather than a smaller claim"
    ),
    "scan_reaches_anchor": (
        "the restored wallet scanned at least to the anchor height, so a balance it reports is a "
        "balance at or after the block the claim describes"
    ),
}


class ChainUnavailable(XzprvError, RuntimeError):
    """The chain reader could not answer, which is never a pass.

    An ``XzprvError`` because it is a refusal this build makes, and the command
    line answers every one of those the same way: a line saying what was refused
    and a non-zero exit, not a traceback. It is a ``RuntimeError`` as well, which
    is what it was before that: a caller written against the first version catches
    it either way, and a class that stopped being one would silently stop being
    caught.
    """


class ChainFacts(Protocol):
    """What the checker needs from a chain, and nothing more.

    A node answers all three: a block by height, its hash, and the transactions
    it carries. No balance is asked of a chain, because a chain does not have
    one to give: amounts are encrypted to the wallet's keys.
    """

    network: str

    def block_hash(self, height: int) -> str | None: ...

    def block_txids(self, height: int) -> Sequence[str]: ...


@dataclass(frozen=True)
class RestoredAddress:
    index: int
    address: str
    balance_piconero: int
    outputs: tuple[claim_module.Output, ...] = ()


@dataclass(frozen=True)
class RestoredWallet:
    """What a restored wallet reports about itself."""

    network: str
    scanned_height: int
    addresses: tuple[RestoredAddress, ...]
    # Which protocol generation the wallet's outputs came from, when the report
    # says. A report that does not say is not assumed to be RingCT: the comparison
    # then refuses to claim it compared generations, and says so in its detail.
    protocol: str | None = None

    def by_address(self) -> dict[str, RestoredAddress]:
        return {entry.address: entry for entry in self.addresses}

    def outputs_by_key(self) -> dict[tuple[str, int], claim_module.Output]:
        return {(output.txid, output.index): output for entry in self.addresses for output in entry.outputs}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "RestoredWallet":
        if not isinstance(data, Mapping):
            raise BackupError("a restored wallet report is an object")
        network = data.get("network")
        if network not in claim_module.NETWORKS:
            raise BackupError(f"a restored wallet report names a network in {', '.join(claim_module.NETWORKS)}")
        scanned = data.get("scanned_height")
        if not isinstance(scanned, int) or isinstance(scanned, bool) or scanned < 0:
            raise BackupError("a restored wallet report carries a whole-number scanned height")
        raw = data.get("addresses", [])
        if not isinstance(raw, Sequence) or isinstance(raw, (str, bytes)):
            raise BackupError("a restored wallet report's addresses are a list")
        entries = []
        for item in raw:
            if not isinstance(item, Mapping):
                raise BackupError("a restored address is an object")
            index = item.get("index")
            address = item.get("address")
            balance = item.get("balance_piconero")
            if not isinstance(index, int) or isinstance(index, bool) or index < 0:
                raise BackupError("a restored address index is a whole number, not negative")
            if not isinstance(address, str) or not address:
                raise BackupError("a restored address is a non-empty string")
            if not isinstance(balance, int) or isinstance(balance, bool) or balance < 0:
                raise BackupError("a restored balance is a whole number of piconero, not negative")
            outputs = tuple(
                claim_module.Output.from_dict(output, None)
                for output in item.get("outputs", [])
            )
            entries.append(RestoredAddress(index=index, address=address, balance_piconero=balance, outputs=outputs))
        protocol = data.get("protocol")
        if protocol is not None:
            claim_module._require(
                protocol in claim_module.PROTOCOLS,
                f"a restored wallet report's protocol is one of {', '.join(claim_module.PROTOCOLS)}",
            )
        return cls(
            network=network,
            scanned_height=scanned,
            addresses=tuple(entries),
            protocol=protocol,
        )


class RecordedChain:
    """A chain read from a record: what a node answered, written down.

    This is the shape the checker is tested against and the shape a run can be
    replayed from. It is a record, not a node: a height the record does not hold
    is reported as a height this chain does not show, exactly as a node would
    answer for a block it does not have.
    """

    def __init__(self, network: str, blocks: Mapping[int, Mapping[str, Any]]):
        if network not in claim_module.NETWORKS:
            raise BackupError(f"a recorded chain names a network in {', '.join(claim_module.NETWORKS)}")
        self.network = network
        self._blocks = {int(height): dict(block) for height, block in blocks.items()}

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "RecordedChain":
        if not isinstance(data, Mapping):
            raise BackupError("a recorded chain is an object")
        raw_blocks = data.get("blocks", {})
        if not isinstance(raw_blocks, Mapping):
            raise BackupError("a recorded chain's blocks are an object keyed by height")
        blocks: dict[int, dict] = {}
        for height, block in raw_blocks.items():
            # A record is a file someone edits, so a height that is not a number
            # and a block that is not an object are refusals with the offending
            # height named, not a ValueError out of int() and a traceback.
            if isinstance(height, bool):
                raise BackupError(f"a recorded chain's block height {height!r} is not a number")
            try:
                number = int(height)
            except (TypeError, ValueError):
                raise BackupError(
                    f"a recorded chain's block height {height!r} is not a whole number"
                ) from None
            if number < 0:
                raise BackupError(f"a recorded chain's block height {number} is negative")
            if not isinstance(block, Mapping):
                raise BackupError(f"the block recorded at height {number} is not an object")
            blocks[number] = dict(block)
        return cls(str(data.get("network", "")), blocks)

    def block_hash(self, height: int) -> str | None:
        block = self._blocks.get(int(height))
        if block is None:
            return None
        value = block.get("hash")
        return value if isinstance(value, str) else None

    def block_txids(self, height: int) -> Sequence[str]:
        block = self._blocks.get(int(height))
        if block is None:
            return ()
        txids = block.get("txids", ())
        return tuple(txid for txid in txids if isinstance(txid, str))

    def heights(self) -> tuple[int, ...]:
        return tuple(sorted(self._blocks))


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str

    @property
    def meaning(self) -> str:
        return CHECK_MEANINGS[self.name]

    def as_dict(self) -> dict:
        return {"name": self.name, "ok": self.ok, "detail": self.detail, "meaning": self.meaning}


@dataclass(frozen=True)
class Report:
    status: str
    checks: tuple[CheckResult, ...]
    claim: claim_module.Claim | None = None
    notes: tuple[str, ...] = ()

    @property
    def failed(self) -> list[str]:
        return [check.name for check in self.checks if not check.ok]

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "checks": [check.as_dict() for check in self.checks],
            "failed_checks": self.failed,
            "claim": self.claim.as_dict() if self.claim else None,
            "notes": list(self.notes),
        }


def _amount_note(claim: claim_module.Claim) -> str:
    outputs = claim.outputs
    if not outputs:
        return "the claim lists no receipts, so no amount in it is a chain fact"
    visible = sum(1 for output in outputs if output.amount_source == claim_module.AMOUNT_VISIBLE)
    return (
        f"{len(outputs)} receipt(s) claimed: {visible} carry an amount the chain shows, "
        f"{len(outputs) - visible} carry an amount the wallet decrypted. The chain check anchors the "
        "transaction and the block; it does not confirm a decrypted amount, and this report does not "
        "call one a chain fact. A receipt's index is the wallet's attribution rather than a position "
        "the chain confirms, and the restore comparison is what checks it."
    )


def check_container(
    container: bytes,
    key: hybrid.KemSecretKey,
    restored: RestoredWallet,
    chain: ChainFacts,
) -> Report:
    """Open a sealed backup and check its claim against a restore and a chain."""

    checks: list[CheckResult] = []

    def record(name: str, ok: bool, detail: str) -> None:
        checks.append(CheckResult(name=name, ok=ok, detail=detail))

    def report(claim: claim_module.Claim | None, notes: Sequence[str] = ()) -> Report:
        status = PASS if all(check.ok for check in checks) else FAIL
        return Report(status=status, checks=tuple(checks), claim=claim, notes=tuple(notes))

    try:
        envelope = container_module.open_container(container, key)
    except (BackupError, TypeError, ValueError) as exc:
        # BackupError is the package's own refusal; TypeError is a caller passing
        # something that is not a container or a key; ValueError is a primitive
        # refusing key material. All three are a refusal, and none of them should
        # reach a person as a traceback.
        record("container_authenticates", False, f"the container did not open: {exc}")
        return report(None, ("nothing was checked, because the bytes are not the bytes that were sealed",))
    record("container_authenticates", True, "the container opened under this key and every byte authenticated")

    try:
        claim, payload = claim_module.unwrap(envelope)
    except BackupError as exc:
        record("claim_present", True, "the payload carries a claim envelope")
        record("claim_well_formed", False, str(exc))
        return report(None)
    if claim is None:
        record("claim_present", False, "this container carries no restore claim, so there is nothing to check against")
        return report(None, (f"the payload is {len(payload)} bytes and begins with no claim",))
    record("claim_present", True, f"the claim names {len(claim.addresses)} address(es) and {len(claim.outputs)} receipt(s)")
    record(
        "claim_well_formed",
        True,
        f"schema {claim.schema}, anchored at height {claim.anchor_height}, written by {claim.software}",
    )

    same_network = claim.network == restored.network == chain.network
    record(
        "network_agrees",
        same_network,
        f"claim {claim.network}, chain {chain.network}, restored wallet {restored.network}",
    )

    anchor_hash = chain.block_hash(claim.anchor_height)
    record(
        "anchor_block_is_on_chain",
        anchor_hash is not None,
        f"the chain {'shows' if anchor_hash is not None else 'does not show'} a block at height {claim.anchor_height}",
    )
    if anchor_hash is not None:
        record(
            "anchor_hash_matches",
            anchor_hash == claim.anchor_hash,
            f"chain hash {anchor_hash}, claim hash {claim.anchor_hash}",
        )

    restored_by_address = restored.by_address()
    missing = [entry.address for entry in claim.addresses if entry.address not in restored_by_address]
    wrong_index = [
        f"{entry.address} at index {entry.index} in the claim, {restored_by_address[entry.address].index} in the restore"
        for entry in claim.addresses
        if entry.address in restored_by_address and restored_by_address[entry.address].index != entry.index
    ]
    address_problems = []
    if missing:
        address_problems.append(f"missing {missing}")
    address_problems.extend(wrong_index)
    record(
        "addresses_recovered",
        not address_problems,
        (
            "every claimed address came back at the index the claim gives it"
            if not address_problems
            else "; ".join(address_problems)
        ),
    )

    restored_outputs = restored.outputs_by_key()
    absent, differing = [], []
    # A receipt from one protocol generation is not the same object as a receipt
    # from another, so a claim and a restore that name different generations are
    # not compared at all: the check fails and names both, because comparing across
    # generations would be comparing two different things.
    generations = sorted(
        {
            (output.protocol, restored.protocol)
            for output in claim.outputs
            if output.protocol is not None
            and restored.protocol is not None
            and output.protocol != restored.protocol
        }
    )
    for output in claim.outputs:
        found = restored_outputs.get((output.txid, output.index))
        if found is None:
            absent.append(f"{output.txid}:{output.index}")
        elif (found.height, found.amount_piconero) != (output.height, output.amount_piconero):
            differing.append(
                f"{output.txid}:{output.index} claimed at height {output.height} for {output.amount_piconero}, "
                f"restored at height {found.height} for {found.amount_piconero}"
            )
    if generations:
        pairs = "; ".join(
            f"claim {claimed}, restore {restored_side}" for claimed, restored_side in generations
        )
        detail = (
            f"nothing was compared across protocol generations: {pairs}. A receipt from one "
            "generation is not the receipt of another"
        )
    elif not absent and not differing:
        detail = f"all {len(claim.outputs)} claimed receipt(s) came back with the same height and amount"
        if any(output.protocol is not None for output in claim.outputs) and restored.protocol is not None:
            detail += f", inside the {restored.protocol} generation"
        elif any(output.protocol is not None for output in claim.outputs):
            detail += (
                "; the restore report does not say which protocol generation it is, so that was "
                "not compared"
            )
    else:
        detail = f"absent {absent or 'none'}; differing {differing or 'none'}"
    record(
        "outputs_recovered",
        not absent and not differing and not generations,
        detail,
    )

    unanchored = []
    # One read per height, not one per receipt: against a node the second shape
    # is one RPC for every receipt a claim lists.
    txids_by_height: dict[int, Sequence[str]] = {}
    for output in claim.outputs:
        if output.height not in txids_by_height:
            txids_by_height[output.height] = chain.block_txids(output.height)
        txids = txids_by_height[output.height]
        if output.txid not in txids:
            unanchored.append(f"{output.txid} is not in the block at height {output.height}")
    record(
        "receipts_are_anchored",
        not unanchored,
        (
            f"every claimed receipt's transaction is in the block the chain shows at its height"
            if not unanchored
            else "; ".join(unanchored[:5]) + (" …" if len(unanchored) > 5 else "")
        ),
    )

    balance_mismatch = []
    compared = 0
    for entry in claim.addresses:
        found = restored_by_address.get(entry.address)
        if found is None:
            continue
        compared += 1
        if found.balance_piconero != entry.total_piconero:
            balance_mismatch.append(
                f"{entry.address}: claim {entry.total_piconero}, restored {found.balance_piconero}"
            )
    # A balance is only compared for an address the restore actually returned, so
    # the check states how many it compared and fails when the restore returned
    # fewer than the claim lists. An address the restore never derived has no
    # balance to agree with, and calling that agreement would be a vacuous pass.
    record(
        "restored_balances_match_claim",
        compared == len(claim.addresses) and not balance_mismatch,
        (
            f"the restored balance behind all {compared} claimed address(es) is the claimed sum"
            if compared == len(claim.addresses) and not balance_mismatch
            else f"compared {compared} of {len(claim.addresses)} claimed address(es)"
            + (f"; {('; '.join(balance_mismatch[:5]))}" if balance_mismatch else "")
        ),
    )

    claimed_addresses = set(claim.address_set())
    extra = [
        f"{entry.address} holds {entry.balance_piconero}"
        for entry in restored.addresses
        if entry.address not in claimed_addresses and entry.balance_piconero != 0
    ]
    record(
        "no_unclaimed_balance",
        not extra,
        (
            "the restored wallet holds nothing outside the claim"
            if not extra
            else f"the restored wallet reports balance the claim does not list: {'; '.join(extra[:5])}"
        ),
    )

    record(
        "scan_reaches_anchor",
        restored.scanned_height >= claim.anchor_height,
        f"restored wallet scanned to {restored.scanned_height}, claim anchored at {claim.anchor_height}",
    )

    return report(claim, (_amount_note(claim),))


def check_files(container_path, key, restored: RestoredWallet, chain: ChainFacts) -> Report:
    """The same check, over a container on disk.

    The file is read through ``container.read_container_file``, which refuses an
    oversized file before reading it, so a container a stranger sent costs a stat
    rather than its own length in memory here too.
    """

    from pathlib import Path

    return check_container(
        container_module.read_container_file(Path(container_path)), key, restored, chain
    )


def catalogue() -> list[tuple[str, str]]:
    """Every check and what it proves, in the order the checker runs them."""

    return list(CHECK_MEANINGS.items())


__all__ = [
    "CHECK_MEANINGS",
    "ChainFacts",
    "ChainUnavailable",
    "CheckResult",
    "RecordedChain",
    "Report",
    "RestoredAddress",
    "RestoredWallet",
    "catalogue",
    "check_container",
    "check_files",
]
