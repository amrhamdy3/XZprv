# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The two failures this package has: a refusal, and a missing dependency."""

from __future__ import annotations

import sys

INSTALL_HINT = "python3 -m pip install 'xzprv[backup]'"


def install_hint() -> str:
    """How to get the libraries the sealed backup needs, said for this build.

    A frozen build - the one-file desktop binary PyInstaller makes - carries its
    own Python and never reads a package installed on the machine, so a pip
    install is advice its user cannot follow. It gets what is true there
    instead: this build does not carry the sealed backup, and the Python install
    is the route to it.
    """

    if getattr(sys, "frozen", False):
        return (
            "This desktop build does not carry the sealed backup: it runs its own Python and "
            "never reads an installed package, so the Python install is the route to it: "
            f"{INSTALL_HINT}"
        )
    return f"Install it with: {INSTALL_HINT}"


class BackupError(Exception):
    """A container, a key file or a request this build refuses.

    One type for every refusal on this path on purpose: a caller that has to
    tell "wrong key" from "altered file" by exception class will get it wrong,
    and both answers are the same answer, which is that this container does not
    open.
    """


class BackupUnavailable(BackupError):
    """The libraries the key agreement and the cipher need are not installed.

    A refusal to run, not a refusal to open: nothing was read and nothing was
    written. The message names the extra that installs them.
    """
