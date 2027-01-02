# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Seed handling: show it once, export it on purpose, restore from it.

This is the one module in the package that touches key material, and the rules
it keeps are the reason it is one module:

* the seed is read from the engine only when a person asked for it, in a
  command whose whole purpose is that (``new``, ``export-seed``);
* it is printed to the terminal that asked for it, and nowhere else: never in
  JSON output, never in a report, never in a log line, never in an exception
  message;
* it is written to a file only when the caller named that file, with mode 0600,
  and never over an existing file;
* a seed read for a restore is used once and dropped: it is not echoed back,
  not summarised, and its words never appear in an error message.

Everything else in the wallet can be driven without ever seeing a seed.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path
from typing import Callable, Sequence

from .errors import XzprvError
from .networks import Network, profile
from .receive import format_xmr

SEED_WORDS = 25
CONFIRM_PHRASE = "wrote it down"
MAX_SEED_BYTES = 4096
MIN_PASSWORD_LENGTH = 8


class SeedError(XzprvError):
    """A seed operation was refused, and why. Never carries seed material."""


def normalise_seed(text: str) -> str:
    """One space between words, no leading or trailing whitespace."""

    return " ".join((text or "").split())


def word_count(text: str) -> int:
    return len(normalise_seed(text).split())


def validate_seed(text: str) -> str:
    """A seed that can be restored, or a refusal that never quotes it."""

    seed = normalise_seed(text)
    if not seed:
        raise SeedError("no seed was given")
    count = word_count(seed)
    if count != SEED_WORDS:
        raise SeedError(
            f"this seed has {count} words; this build restores the 25-word Monero seed only. "
            "The 13-word MyMonero seed and the 24-word and 25-word non-English seeds are not "
            "read here, so a seed of that shape is refused rather than restored as a different "
            "wallet. Nothing was restored."
        )
    if any(not word.isalpha() for word in seed.split()):
        raise SeedError("this seed has a word that is not letters; nothing was restored")
    return seed


def seed_grid(seed: str) -> tuple[str, ...]:
    """The seed as numbered words, five to a line, so it can be copied by hand."""

    words = normalise_seed(seed).split()
    lines = []
    for start in range(0, len(words), 5):
        row = words[start : start + 5]
        lines.append("   ".join(f"{start + index + 1:>2}. {word:<10}" for index, word in enumerate(row)))
    return tuple(lines)


# The one line that answers the question a person is asked most often in a
# wallet's worst moment, and the one no other message here says: a seed is
# asked for by people who are stealing it, never by anyone who is helping.
PHISHING_WARNING = (
    "Nobody who can help you needs these words. There is no support line, no restore service and "
    "no giveaway that asks for them: anyone who asks for your seed is stealing from you. If someone "
    "is asking now, stop and close that window."
)


def creation_warning(network: Network) -> tuple[str, ...]:
    return (
        "This is your wallet's seed. It is the wallet: anyone who reads it can spend everything in it.",
        PHISHING_WARNING,
        "Write it down now, on paper, and keep it somewhere you control. Do not photograph it, do not "
        "put it in a chat, a note or a password manager you would not trust with the money.",
        f"It is shown once, here. To see it again you need this wallet file and the passphrase that unlocks it: "
        f"`xzprv export-seed`.",
        f"This wallet is on {profile(network).label}.",
    )


def export_warning() -> tuple[str, ...]:
    return (
        "You are about to print the seed of this wallet.",
        "Anyone who sees this terminal, this scrollback or a recording of this session can take "
        "everything in the wallet, and a seed cannot be un-seen: the only remedy is moving the money "
        "to a new wallet.",
        "If you are exporting it to keep a backup, write it down or write it to a file with "
        "`--out FILE`, which is created with mode 0600 and never overwritten.",
    )


def write_seed_file(path: str | Path, seed: str) -> Path:
    """Write the seed to a new file only this user can read. Never overwrites."""

    target = Path(path).expanduser()
    parent = target.parent
    if parent and not parent.exists():
        parent.mkdir(parents=True, mode=0o700)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        handle = os.open(target, flags, 0o600)
    except FileExistsError as exc:
        raise SeedError(f"{target} already exists; refusing to overwrite a file that may hold a seed") from exc
    except OSError as exc:
        raise SeedError(f"could not create {target}: {exc.strerror}") from exc
    try:
        os.write(handle, (normalise_seed(seed) + "\n").encode("utf-8"))
        os.fsync(handle)
    finally:
        os.close(handle)
    os.chmod(target, 0o600)
    return target


def read_seed_file(path: str | Path) -> str:
    """Read a seed from a file that nobody else can read."""

    source = Path(path).expanduser()
    try:
        info = source.stat()
    except OSError as exc:
        raise SeedError(f"could not read {source}: {exc.strerror}") from exc
    if info.st_size > MAX_SEED_BYTES:
        raise SeedError(f"{source} is {info.st_size} bytes, which is not a seed file")
    if info.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise SeedError(
            f"{source} is readable by other users (mode {stat.S_IMODE(info.st_mode):o}); "
            f"run `chmod 600 {source}` first"
        )
    return source.read_text(encoding="utf-8")


def password_from(prompt: str = "wallet passphrase: ") -> str:
    """Ask for the wallet password without echoing it.

    A process with no terminal - a pipe, a CI job, a wrapper - makes getpass
    raise instead of prompting: EOFError when there is no input, OSError from
    termios when there is no terminal to put in raw mode. Both are the same
    situation and both get the same one-line refusal, because a traceback out of
    a command that handles seeds is not something a user should have to read.
    """

    import getpass

    try:
        return getpass.getpass(prompt)
    except (EOFError, OSError) as exc:
        raise SeedError(
            "no terminal to ask for the wallet passphrase on; run this in a terminal, or "
            "run it with a wallet that has no passphrase"
        ) from exc


def new_wallet(
    engine,
    *,
    wallet_name: str,
    network: Network,
    password: str,
    confirm: Callable[[str], str] | None = None,
    out=None,
    birth_height: int | None = None,
    birth_height_source: str = "",
) -> dict:
    """Create a wallet and show its seed once, with the warning, then ask for confirmation.

    ``confirm`` is the way a person says they wrote it down; it is called with a
    prompt and returns what they typed. Passing ``None`` skips the confirmation,
    which is what a script or a test does deliberately.
    """

    if password and len(password) < MIN_PASSWORD_LENGTH:
        raise SeedError(f"a wallet password must be at least {MIN_PASSWORD_LENGTH} characters")
    if birth_height is not None and (
        isinstance(birth_height, bool) or not isinstance(birth_height, int) or birth_height < 0
    ):
        raise SeedError(f"a birth height must be a non-negative block height, not {birth_height!r}")
    engine.create_wallet(wallet_name, password)
    seed = engine.reveal_seed()
    stream = out or _stdout()
    try:
        print("WARNING", file=stream)
        for line in creation_warning(network):
            print(f"  {line}", file=stream)
        print("", file=stream)
        for line in seed_grid(seed):
            print(f"  {line}", file=stream)
        print("", file=stream)
        if birth_height is None:
            print(
                f"  birth height: not recorded ({birth_height_source or 'no node answered, so there was nothing to read'})",
                file=stream,
            )
        else:
            print(
                f"  birth height {birth_height} ({birth_height_source or 'read from the node'})",
                file=stream,
            )
        print("", file=stream)
        if confirm is not None:
            for _attempt in range(3):
                typed = normalise_seed(confirm(f'Type "{CONFIRM_PHRASE}" once you have written it down: '))
                if typed == CONFIRM_PHRASE:
                    break
                print("that is not the phrase; the seed is still on screen above", file=stream)
            else:
                print(
                    "the phrase was not typed, so treat this seed as unrecorded. It is still in this "
                    "wallet file: `xzprv export-seed` will show it again once you set a password.",
                    file=stream,
                )
    finally:
        seed = ""
    return {
        "wallet": wallet_name,
        "network": network.value,
        "address": engine.address(),
        "seed_shown": True,
        "seed_words": SEED_WORDS,
        "password_protected": bool(password),
        "birth_height": birth_height,
        "birth_height_source": birth_height_source
        or ("no node answered, so there was nothing to read" if birth_height is None else "read from the node"),
    }


def export_seed(engine, *, password: str, out: str | None = None) -> dict:
    """Print the wallet's seed, for a wallet that has a password.

    The engine is already open on the wallet: this function never opens it, so
    the password check is the caller's and is the one the engine enforces.
    """

    if not password:
        raise SeedError(
            "this wallet has no password, so its seed is protected by nothing. "
            "Set one with `xzprv set-password` first, then export."
        )
    seed = engine.reveal_seed()
    written = None
    try:
        for line in export_warning():
            print(f"  {line}")
        print()
        for line in seed_grid(seed):
            print(f"  {line}")
        print()
        if out:
            written = write_seed_file(out, seed)
            print(f"written to {written} (mode 0600, not overwritten if it exists)")
    finally:
        seed = ""
    return {"exported": True, "seed_words": SEED_WORDS, "file": str(written) if written else None}


def restore_wallet(
    engine,
    *,
    wallet_name: str,
    seed: str,
    restore_height: int,
    password: str,
    network: Network,
    seed_offset: str = "",
    expect_address: str = "",
) -> dict:
    """Restore a wallet from a seed and a height, then read what the engine derived.

    ``expect_address`` is the address the person says this wallet should have,
    from a payment they received or a backup. A restore that derives any other
    address is a different wallet, and the caller reports it as a failure that
    names both instead of a success with a zero balance. The comparison is a
    string comparison on the address the engine derived: it never needs the seed,
    the offset or the expected address's keys.
    """

    clean = validate_seed(seed)
    if isinstance(restore_height, bool) or not isinstance(restore_height, int) or restore_height < 0:
        raise SeedError(f"a restore height must be a non-negative block height, not {restore_height!r}")
    if password and len(password) < MIN_PASSWORD_LENGTH:
        raise SeedError(f"a wallet password must be at least {MIN_PASSWORD_LENGTH} characters")
    if not isinstance(seed_offset, str):
        raise SeedError("a seed offset must be text")
    if not isinstance(expect_address, str):
        raise SeedError("an expected address must be text")
    expected = expect_address.strip()
    try:
        if seed_offset:
            # Only an engine that takes an offset is asked for one: an engine
            # without support fails loudly here instead of silently deriving the
            # plain wallet.
            engine.restore_wallet(wallet_name, clean, restore_height, password, seed_offset=seed_offset)
        else:
            engine.restore_wallet(wallet_name, clean, restore_height, password)
    finally:
        clean = ""
    engine.refresh()
    balance = engine.balance()
    address = engine.address()
    return {
        "wallet": wallet_name,
        "network": network.value,
        "address": address,
        "restore_height": restore_height,
        "balance_piconero": balance.total,
        "spendable_piconero": balance.spendable,
        "height": engine.height(),
        "seed_offset_applied": bool(seed_offset),
        "expected_address": expected,
        # None when nobody named an address to expect: no claim either way.
        "address_matches_expected": (address == expected) if expected else None,
    }


def wrong_wallet_lines(result: dict, expected: str) -> tuple[str, ...]:
    """The four lines a restore prints when it derived a wallet nobody meant.

    A restore with the offset left out returns a *different valid wallet*: the
    phrase is right, the address is wrong, and the balance is zero because
    nobody paid that address. Reported as "restored, 0 XMR" that reads like a
    lost wallet, so this names the two wallets, says the payment will never
    arrive, and names the flag that fixes it.
    """

    return (
        f"the restored wallet derives {result['address']}",
        f"the address you expected is {expected}",
        f"those are two different wallets: this one holds {result['balance_piconero']} piconero and "
        "will never receive the payment",
        "restore again with --seed-offset and the passphrase this wallet was made with",
    )


def restore_lines(result: dict) -> tuple[str, ...]:
    return (
        f"restored {result['wallet']} on {result['network']}, from height {result['restore_height']}",
        f"  address {result['address']}",
        f"  balance {result['balance_piconero']} piconero ({format_xmr(result['balance_piconero'])} XMR), "
        f"spendable {result['spendable_piconero']} piconero",
        f"  scanned to height {result['height']}",
        "  the seed was used and dropped; it is not in this output, and not in any log",
        f"  {PHISHING_WARNING}",
        "  a seed offset was applied: this is the wallet that offset derives, not the plain one"
        if result.get("seed_offset_applied")
        else (
            "  no seed offset was given. If the wallet you are restoring was made with one, this is a "
            "different wallet with an empty balance, and nothing in the seed can tell you which one "
            "you got: restore again with --seed-offset"
        ),
    )


def _stdout():
    import sys

    return sys.stdout
