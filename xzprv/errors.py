# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Error types for the XZprv scaffold."""

from __future__ import annotations


class XzprvError(Exception):
    """Base class for every error this scaffold raises."""


class FixtureError(XzprvError):
    """A fixture file is malformed, unsafe, or not allowed at this stage."""


class EngineError(XzprvError):
    """An engine failed, or was configured in a way we refuse."""


class EngineUnavailable(XzprvError):
    """An engine cannot serve this request yet.

    Raised instead of returning placeholder data, so an unavailable engine can
    never look like a passing recovery.
    """
