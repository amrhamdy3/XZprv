# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The command line for sealed backups.

``keygen`` makes a key pair, ``seal`` writes a container, ``open`` recovers the
file inside one, and ``describe`` reads a container's header without a key. The
secret key never leaves the key file unless the caller asks for a public key,
which is not secret.

Nothing here touches a network, a wallet or a chain. A container is a file
encrypted to a public key, and this is the only thing the commands do.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Sequence

from . import claim as claim_module
from . import container as container_module
from . import format as container_format
from . import keys as key_file
from .. import __version__ as XZPRV_VERSION
from ..errors import XzprvError
from .errors import BackupError, BackupUnavailable
from .format import KIND_BACKUP, KIND_WALLET

_KIND_BY_NAME = {"wallet": KIND_WALLET, "backup": KIND_BACKUP}

# A key file opens every container sealed to its key, and `open` writes the
# plaintext back out, which for a wallet backup is the wallet. Both are written
# owner-only: `Path.write_bytes` asks the system for the default mode, which is
# 0o644 on a normal machine, and that is a copy for anyone who can list the
# directory.
SECRET_FILE_MODE = 0o600


def _write_owner_only(path: Path, data: bytes) -> None:
    """Write a file only its owner can read, all of it or none of it.

    The bytes go to a temporary file in the same directory and are renamed over
    the target only once they are all written and on disk. Writing straight into
    the target left a prefix of the recovery at the path the user asked for when
    the write could not finish, and with ``--force`` over an older recovery it
    destroyed the good copy first: a backup that half-wrote and looks like a file
    is the failure this whole path exists to prevent.

    The temporary is created by ``mkstemp``, which asks the system for 0o600, so
    the secret is never readable to anyone else at any point. Where that mode is
    not what the platform gives, it is tightened on the descriptor before a byte
    is written, and the file is empty while it is still a temporary.
    """

    directory = path.parent if str(path.parent) else Path(".")
    descriptor, temporary = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".part", dir=str(directory)
    )
    try:
        try:
            os.fchmod(descriptor, SECRET_FILE_MODE)
        except (AttributeError, OSError):
            # Windows has no fchmod, and a filesystem can refuse one.
            os.chmod(temporary, SECRET_FILE_MODE)
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        # The descriptor is closed by fdopen's context manager when the write
        # itself failed, and still open when it failed before that; closing an
        # already-closed descriptor is an error, so the close is guarded and the
        # unlink is what must not be skipped.
        with contextlib.suppress(OSError):
            os.close(descriptor)
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise
    # The rename is what makes the new file visible; fsyncing the directory is
    # what makes the rename survive a power loss, and not every filesystem or
    # platform allows it, so it is best effort and after the file is in place.
    with contextlib.suppress(OSError, AttributeError):
        directory_descriptor = os.open(directory, os.O_RDONLY)
        try:
            os.fsync(directory_descriptor)
        finally:
            os.close(directory_descriptor)


def _kind(value: str) -> int:
    try:
        return _KIND_BY_NAME[value]
    except KeyError:
        raise argparse.ArgumentTypeError(
            f"unknown kind {value!r}; choose one of {', '.join(sorted(_KIND_BY_NAME))}"
        ) from None


def _refuse_to_replace_a_key_file(target: Path, *, force: bool) -> None:
    """Refuse to replace a file that is already a key file, unless --force.

    A key file opens every container sealed to its key, so replacing one without
    saying so orphans every backup that key could open, and nothing on disk says
    which backups those were. A file that is not a key file is not protected: it
    is replaced and tightened to owner-only, which is what keeps a stale file of
    the right name from being a trap.
    """

    if force or not target.exists():
        return
    try:
        existing = target.read_bytes()
    except OSError:
        return
    # The file is recognised by what it is, not by its length: a suite 2 key file
    # is a different size, and a length test would have let this replace one
    # without --force, which is the whole thing this guard exists to stop.
    if not existing.startswith(key_file.MAGIC):
        return
    try:
        key_file.decode_secret_key(existing)
    except BackupError:
        return
    raise BackupError(
        f"{target} already holds a key file; replacing it makes every container sealed to that "
        "key unopenable. Pass --force to replace it anyway."
    )


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="xzprv backup",
        description=(
            "Seal a wallet file or a backup to a hybrid key (X25519 with a post-quantum "
            "KEM; `xzprv backup suites` lists the ones this build knows), open it again, and "
            "check a restore against what the sealed claim says. "
            "Needs the 'backup' extra: pip install 'xzprv[backup]'."
        ),
    )
    sub = parser.add_subparsers(dest="backup_command")

    keygen = sub.add_parser("keygen", help="write a new key pair to a key file")
    keygen.add_argument("--out", required=True, help="path of the secret key file to write")
    keygen.add_argument(
        "--public-out",
        default=None,
        help="also write the public key as a text file someone can send you",
    )
    keygen.add_argument(
        "--force",
        action="store_true",
        help=(
            "replace the key file if one is already there; without this, a file that is already "
            "a key file is refused, because replacing it makes every container sealed to it unopenable"
        ),
    )
    keygen.add_argument(
        "--suite",
        default=None,
        help=(
            "the key agreement suite to generate for, by name; default "
            "x25519-ml-kem-768, the suite the shipped container uses. `suites` lists them"
        ),
    )
    keygen.add_argument("--json", action="store_true", help="emit JSON")

    suites = sub.add_parser("suites", help="list the key-agreement suites this build knows")
    suites.add_argument("--json", action="store_true", help="emit JSON")

    pubkey = sub.add_parser("pubkey", help="print the public key of a key file")
    pubkey.add_argument("--key", required=True, help="path of the secret key file")
    pubkey.add_argument("--out", default=None, help="write the public key text here instead of stdout")
    pubkey.add_argument("--json", action="store_true", help="emit JSON")

    seal = sub.add_parser("seal", help="seal a file to a public key")
    seal.add_argument("--to", required=True, help="the recipient's public key file")
    seal.add_argument("--in", dest="source", required=True, help="the file to seal")
    seal.add_argument("--out", required=True, help="where to write the container")
    seal.add_argument(
        "--kind",
        type=_kind,
        default=KIND_BACKUP,
        help="what the container holds: backup (default) or wallet",
    )
    seal.add_argument(
        "--claim",
        default=None,
        help="a restore claim (JSON) to seal around the file, so a restore can be checked against a chain",
    )
    seal.add_argument("--json", action="store_true", help="emit JSON")

    open_command = sub.add_parser("open", help="recover the file inside a container")
    open_command.add_argument("--key", required=True, help="path of the secret key file")
    open_command.add_argument("--in", dest="source", required=True, help="the container to open")
    open_command.add_argument("--out", required=True, help="where to write the recovered file")
    open_command.add_argument(
        "--expect-kind",
        type=_kind,
        default=None,
        help="refuse unless the container holds this kind",
    )
    open_command.add_argument(
        "--expect-fingerprint",
        default=None,
        help="refuse unless the container is sealed to this public key fingerprint",
    )
    open_command.add_argument(
        "--force",
        action="store_true",
        help="overwrite the output file if one is already there",
    )
    open_command.add_argument(
        "--claim-out",
        default=None,
        help="write the restore claim carried inside the container here, if it carries one",
    )
    open_command.add_argument("--json", action="store_true", help="emit JSON")

    check = sub.add_parser(
        "restore-check",
        help="check a sealed claim against a restored wallet and a chain",
    )
    check.add_argument("--container", required=True, help="the sealed container to open")
    check.add_argument("--key", required=True, help="path of the secret key file")
    check.add_argument("--restored", required=True, help="what the restored wallet reports (JSON)")
    source = check.add_mutually_exclusive_group(required=True)
    source.add_argument("--chain", help="the chain's answers, recorded (JSON)")
    source.add_argument(
        "--chain-daemon",
        default=None,
        help="ask this monerod instead of reading a record, such as 127.0.0.1:38081",
    )
    check.add_argument(
        "--allow-remote-daemon",
        action="store_true",
        help="with --chain-daemon, allow an address that is not on this machine",
    )
    check.add_argument("--json", action="store_true", help="emit JSON")

    attest_keygen = sub.add_parser(
        "attest-keygen", help="write an Ed25519 key pair for signing restore attestations"
    )
    attest_keygen.add_argument("--out", required=True, help="path of the secret key file to write")
    attest_keygen.add_argument("--public-out", default=None, help="also write the public key file")
    attest_keygen.add_argument("--json", action="store_true", help="emit JSON")

    attest = sub.add_parser(
        "attest", help="sign the claim inside a container into a detached attestation"
    )
    attest.add_argument("--container", required=True, help="the sealed container to read the claim from")
    attest.add_argument("--key", required=True, help="the container's secret key file")
    attest.add_argument("--signing-key", required=True, help="the Ed25519 secret key file to sign with")
    attest.add_argument("--out", required=True, help="where to write the attestation")
    attest.add_argument("--json", action="store_true", help="emit JSON")

    verify_attestation = sub.add_parser(
        "verify-attestation", help="check an attestation without the container or the wallet"
    )
    verify_attestation.add_argument("--attestation", required=True, help="the attestation to check")
    verify_attestation.add_argument(
        "--public-key", default=None, help="the public key you expect to have signed it"
    )
    verify_attestation.add_argument("--container", default=None, help="also compare with this container's claim")
    verify_attestation.add_argument("--key", default=None, help="the container's secret key file")
    chain_source = verify_attestation.add_mutually_exclusive_group(required=False)
    chain_source.add_argument("--chain", default=None, help="the chain's answers, recorded (JSON)")
    chain_source.add_argument(
        "--chain-daemon", default=None, help="ask this monerod instead of reading a record"
    )
    verify_attestation.add_argument(
        "--allow-remote-daemon", action="store_true", help="with --chain-daemon, allow a remote address"
    )
    verify_attestation.add_argument("--json", action="store_true", help="emit JSON")

    describe = sub.add_parser("describe", help="read a container's header, without a key")
    describe.add_argument("--in", dest="source", required=True, help="the container to read")
    describe.add_argument("--json", action="store_true", help="emit JSON")

    return parser


def _read_public_key(path: str):
    return key_file.import_public_key(Path(path).read_bytes())


def _keygen(args: argparse.Namespace) -> int:
    from ..backup import kems

    target = Path(args.out)
    _refuse_to_replace_a_key_file(target, force=bool(getattr(args, "force", False)))
    suite = (
        kems.suite_by_name(args.suite) if getattr(args, "suite", None) else kems.suite_for(kems.DEFAULT_SUITE)
    )
    public_key, secret_key = kems.keygen(suite.suite_id)
    encoded = key_file.encode_secret_key(secret_key)
    _write_owner_only(target, encoded)
    public_text = key_file.export_public_key(public_key)
    if args.public_out:
        Path(args.public_out).write_text(public_text, encoding="utf-8")
    result = {
        "key_file": str(target),
        "key_file_bytes": len(encoded),
        "suite": suite.name,
        "public_key_file": args.public_out,
        "public_key": public_text.splitlines()[1],
        "fingerprint": container_format.fingerprint(public_key),
    }
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print(
        f"secret key file: {result['key_file']} ({result['key_file_bytes']} bytes, "
        f"suite {result['suite']}, keep it offline)"
    )
    print("This command never replaces an existing key file: move the old one aside first.")
    if args.public_out:
        print(f"public key file: {result['public_key_file']}")
    print(f"public key fingerprint: {result['fingerprint']}")
    print()
    print("The secret key file opens every container sealed to this key.")
    print("Anyone with the public key can seal a backup to you and cannot open one.")
    return 0


def _suites(args: argparse.Namespace) -> int:
    from ..backup import kems

    rows = kems.catalogue()
    if args.json:
        print(json.dumps(rows, indent=2))
        return 0
    for row in rows:
        print(f"suite {row['suite_id']}: {row['display']} ({row['name']})")
        print(f"  {row['status']}")
        print(f"  {row['note']}")
    return 0


def _pubkey(args: argparse.Namespace) -> int:
    secret_key = key_file.decode_secret_key(Path(args.key).read_bytes())
    # The suite-aware helper: a suite 2 key file is one `keygen --suite` writes,
    # and the suite 1 helper would read its 2,241-byte public half as a damaged
    # ML-KEM-768 one and raise a ValueError out of a command whose job is to
    # print a public key.
    from . import kems

    public_key = kems.public_key_of(secret_key)
    text = key_file.export_public_key(public_key)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    result = {
        "key_file": args.key,
        "public_key_file": args.out,
        "public_key": text.splitlines()[1],
        "fingerprint": container_format.fingerprint(public_key),
    }
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    if args.out:
        print(f"public key written to {args.out}")
        print(f"public key fingerprint: {result['fingerprint']}")
    else:
        print(text, end="")
    return 0


def _seal(args: argparse.Namespace) -> int:
    public_key = _read_public_key(args.to)
    plaintext = _read_plaintext(Path(args.source))
    claim = None
    if args.claim:
        claim = claim_module.claim_from_json(Path(args.claim).read_text(encoding="utf-8"))
        plaintext = claim_module.wrap(plaintext, claim)
    written = container_module.seal_file(args.out, plaintext, public_key, args.kind)
    if args.json:
        print(json.dumps(written, indent=2))
        return 0
    print(
        f"sealed {written['plaintext_bytes']} bytes of {args.source} into {written['container_bytes']} "
        f"bytes at {written['path']}"
    )
    print(
        f"format {written['format']} version {written['format_version']}, kind {written['kind']}, "
        f"{written['overhead_bytes']} bytes of overhead"
    )
    print(f"sealed to: {container_format.fingerprint(public_key)}")
    if claim is not None:
        print(
            f"restore claim: {len(claim.addresses)} address(es), {len(claim.outputs)} receipt(s), "
            f"anchored at height {claim.anchor_height} on {claim.network}"
        )
    return 0


def _read_plaintext(source: Path) -> bytes:
    """Read the file to seal, refusing an oversized one before reading it.

    ``seal`` checks the payload size, but only after the file is in memory: a
    10 GB file was read into this process and then refused. The directory entry
    gives the size for the price of a stat, and the bounded read after it covers
    a file that grows between the two calls.
    """

    size = source.stat().st_size
    limit = container_module.MAX_PAYLOAD
    if size > limit:
        raise BackupError(
            f"this build seals files up to {limit // (1024 * 1024)} MiB; {source} is {size} bytes"
        )
    with source.open("rb") as stream:
        data = stream.read(limit + 1)
    if len(data) > limit:
        raise BackupError(
            f"{source} grew past the {limit // (1024 * 1024)} MiB limit while it was being read; "
            "nothing was sealed"
        )
    return data


def _refuse_oversized(source: Path) -> None:
    """Refuse a container file on its size before anything reads it.

    A container a stranger sent can be any size at all, and reading it to find
    out is the failure this prevents: the size comes from the directory entry, so
    a hostile file costs a stat rather than its own length in memory.
    """

    size = source.stat().st_size
    if size > container_module.MAX_CONTAINER_SIZE:
        raise BackupError(
            f"this build opens containers up to "
            f"{container_module.MAX_PAYLOAD // (1024 * 1024)} MiB of payload; "
            f"that file is {size} bytes"
        )


def _open(args: argparse.Namespace) -> int:
    try:
        secret_key = key_file.decode_secret_key(Path(args.key).read_bytes())
    except OSError as exc:
        # A key file the user cannot read is a refusal naming the path, not a
        # PermissionError traceback out of a command whose job is to say no.
        raise BackupError(f"{args.key}: cannot read the key file: {exc}") from exc
    try:
        _refuse_oversized(Path(args.source))
        container = Path(args.source).read_bytes()
    except OSError as exc:
        # A directory, a file this user cannot read, a device node: the container
        # path is read the same way the key path is, so it is refused the same
        # way rather than as a traceback out of a command whose job is to say no.
        raise BackupError(f"{args.source}: cannot read the container: {exc}") from exc
    described = container_format.describe(container)
    sealed_to = str(described.get("sealed_to", ""))
    if args.expect_fingerprint:
        if sealed_to.strip().lower() != args.expect_fingerprint.strip().lower():
            raise BackupError(
                f"this container is sealed to {sealed_to or 'an unknown key'}, "
                f"not {args.expect_fingerprint}; nothing was written"
            )
    target = Path(args.out)
    # A backup that is opened over the top of an older one loses the older one,
    # and the whole point of the file is that it is the copy that survives.
    if target.exists() and not args.force:
        raise BackupError(f"{target} already exists; pass --force to overwrite it")
    envelope = container_module.open_container(container, secret_key, args.expect_kind)
    claim, plaintext = claim_module.unwrap(envelope)
    if args.claim_out and claim is not None:
        Path(args.claim_out).write_text(
            json.dumps(claim.as_dict(), indent=2, sort_keys=True), encoding="utf-8"
        )
    _write_owner_only(target, plaintext)
    result = {
        "container": args.source,
        "format": described["format"],
        "format_version": described["format_version"],
        "kind": described["kind"],
        "recovered_bytes": len(plaintext),
        "written": str(target),
        "sealed_to": sealed_to,
        "claim": None
        if claim is None
        else {
            "anchor_height": claim.anchor_height,
            "anchor_hash": claim.anchor_hash,
            "network": claim.network,
            "addresses": len(claim.addresses),
            "receipts": len(claim.outputs),
            "claim_file": args.claim_out,
        },
    }
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print(
        f"opened {args.source}: {result['format']} version {result['format_version']}, "
        f"kind {result['kind']}, {result['recovered_bytes']} bytes"
    )
    print(f"written to {result['written']}")
    print(f"sealed to: {result['sealed_to']}")
    if result["claim"] is None:
        print("restore claim: none, so a restore cannot be checked against a chain")
    else:
        print(
            f"restore claim: anchored at height {result['claim']['anchor_height']} on "
            f"{result['claim']['network']}, {result['claim']['addresses']} address(es)"
        )
    return 0


def _restore_check(args: argparse.Namespace) -> int:
    from .. import restorecheck

    secret_key = key_file.decode_secret_key(Path(args.key).read_bytes())
    restored = restorecheck.RestoredWallet.from_dict(
        json.loads(Path(args.restored).read_text(encoding="utf-8"))
    )
    if args.chain_daemon:
        # The live half: the same twelve checks, with a node answering instead of
        # a record. The adapter refuses a remote node unless the caller says so.
        from ..chainfacts import DaemonChain

        chain = DaemonChain(args.chain_daemon, allow_remote=args.allow_remote_daemon)
        source = args.chain_daemon
    else:
        chain = restorecheck.RecordedChain.from_dict(
            json.loads(Path(args.chain).read_text(encoding="utf-8"))
        )
        source = args.chain
    report = restorecheck.check_files(args.container, secret_key, restored, chain)
    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
        return 0 if report.status == restorecheck.PASS else 1
    print(f"restore check: {report.status} (chain: {source})")
    for check in report.checks:
        print(f"  [{'ok' if check.ok else 'FAIL'}] {check.name}: {check.detail}")
    for note in report.notes:
        print(f"  note: {note}")
    if report.claim is not None:
        print(
            f"  claim: {len(report.claim.addresses)} address(es), {len(report.claim.outputs)} receipt(s), "
            f"{report.claim.total_piconero} piconero, anchored at height {report.claim.anchor_height}"
        )
    return 0 if report.status == restorecheck.PASS else 1


def _attest_keygen(args: argparse.Namespace) -> int:
    from .. import attestation

    secret_key = os.urandom(attestation.KEY_LENGTH)
    public_key = attestation.public_key_of(secret_key)
    attestation.write_secret_key(args.out, secret_key)
    if args.public_out:
        Path(args.public_out).write_bytes(attestation.encode_key(public_key, public=True))
    result = {
        "key_file": args.out,
        "key_file_bytes": attestation.KEY_FILE_LENGTH,
        "public_key_file": args.public_out,
        "public_key": public_key.hex(),
        "scheme": "ed25519",
    }
    if args.json:
        print(json.dumps(result, indent=2))
        return 0
    print(f"secret key file: {result['key_file']} ({result['key_file_bytes']} bytes, keep it offline)")
    if args.public_out:
        print(f"public key file: {result['public_key_file']}")
    print(f"public key: {result['public_key']}")
    print()
    print("This key signs restore attestations. It signs files, not transactions: Monero")
    print("mainnet verifies Ed25519 for spends, and an attestation is a statement about a")
    print("wallet, not a payment.")
    return 0


def _attest(args: argparse.Namespace) -> int:
    import time

    from .. import attestation

    secret_key = key_file.decode_secret_key(Path(args.key).read_bytes())
    signing_key = attestation.decode_key(Path(args.signing_key).read_bytes(), public=False)
    container = container_module.read_container_file(Path(args.container))
    claim = attestation.claim_from_container(container, secret_key)
    document = attestation.attest(
        claim,
        signing_key,
        software=f"xzprv {XZPRV_VERSION}",
        created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    )
    Path(args.out).write_text(json.dumps(document, indent=2, sort_keys=True), encoding="utf-8")
    if args.json:
        print(json.dumps({"written": args.out, "scheme": document["scheme"],
                          "claim_digest": document["claim_digest"],
                          "anchor": document["anchor"], "receipts": len(document["receipts"])}, indent=2))
        return 0
    print(f"attestation written to {args.out}")
    print(f"  scheme: {document['scheme']}, signed over {len(attestation.canonical_bytes(document))} canonical bytes")
    print(f"  claim digest: {document['claim_digest']}")
    print(f"  anchor: height {document['anchor']['height']} {document['anchor']['hash']}")
    print(f"  {len(document['addresses'])} address(es), {len(document['receipts'])} receipt(s), {document['total_piconero']} piconero")
    return 0


def _verify_attestation(args: argparse.Namespace) -> int:
    from .. import attestation, restorecheck

    try:
        document = json.loads(Path(args.attestation).read_text(encoding="utf-8"))
    except OSError as exc:
        raise BackupError(f"could not read the attestation at {args.attestation}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise BackupError(
            f"{args.attestation} is not JSON, so it is not an attestation: {exc}"
        ) from exc
    expect = None
    if args.public_key:
        expect = attestation.decode_key(Path(args.public_key).read_bytes(), public=True)
    claim = None
    if args.container:
        if not args.key:
            raise BackupError("--container needs --key: the claim is inside the container")
        secret_key = key_file.decode_secret_key(Path(args.key).read_bytes())
        claim = attestation.claim_from_container(
            container_module.read_container_file(Path(args.container)), secret_key
        )
    chain = None
    if args.chain_daemon:
        from ..chainfacts import DaemonChain

        chain = DaemonChain(args.chain_daemon, allow_remote=args.allow_remote_daemon)
    elif args.chain:
        try:
            chain = restorecheck.RecordedChain.from_dict(
                json.loads(Path(args.chain).read_text(encoding="utf-8"))
            )
        except OSError as exc:
            raise BackupError(f"could not read the chain record at {args.chain}: {exc}") from exc
        except json.JSONDecodeError as exc:
            raise BackupError(f"{args.chain} is not JSON, so it is not a chain record: {exc}") from exc
    report = attestation.verify(document, expect_public_key=expect, claim=claim, chain=chain)
    if args.json:
        print(json.dumps(report.as_dict(), indent=2))
        return 0 if report.status == attestation.PASS else 1
    print(f"attestation: {report.status}")
    for check in report.checks:
        print(f"  [{'ok' if check.ok else 'FAIL'}] {check.name}: {check.detail}")
    for note in report.notes:
        print(f"  note: {note}")
    return 0 if report.status == attestation.PASS else 1


def _describe(args: argparse.Namespace) -> int:
    # Describing reads the file too, and it is the command someone runs first on
    # a file a stranger sent, so it gets the same size guard as `open`.
    _refuse_oversized(Path(args.source))
    described = container_format.describe(Path(args.source).read_bytes())
    if args.json:
        print(json.dumps(described, indent=2))
        return 0
    print(f"container: {args.source}")
    for field, value in described.items():
        print(f"  {field}: {value}")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if not getattr(args, "backup_command", None):
        # `backup` on its own is a usage error and exits 2, which is the code the
        # suite pins; the docs point at `backup --help` for the list instead.
        parser.print_help()
        return 2
    handler = {
        "keygen": _keygen,
        "suites": _suites,
        "pubkey": _pubkey,
        "seal": _seal,
        "open": _open,
        "describe": _describe,
        "restore-check": _restore_check,
        "attest-keygen": _attest_keygen,
        "attest": _attest,
        "verify-attestation": _verify_attestation,
    }[args.backup_command]
    try:
        return handler(args)
    except BackupUnavailable as exc:
        print(f"unavailable: {exc}", file=sys.stderr)
        return 3
    except BackupError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except XzprvError as exc:
        # A refusal from the chain side: no node answered, the node is on another
        # machine, or it answered something this build will not use. It is the same
        # kind of answer as a container that does not open, so it reads the same.
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except OSError as exc:
        # A write that could not finish, a directory where a file was expected, a
        # full disk: the refusal a user can act on, not a traceback. The atomic
        # write in _write_owner_only means nothing was left behind at the target.
        print(f"refused: {exc}", file=sys.stderr)
        return 1


__all__ = ["build_parser", "main"]
