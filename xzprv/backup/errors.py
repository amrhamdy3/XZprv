# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The two failures this package has: a refusal, and a missing dependency."""

from __future__ import annotations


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
