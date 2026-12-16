# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The engines this build knows about."""

from __future__ import annotations

from ..models import Asset
from .base import WalletEngine
from .mock import MockRecoveryEngine
from .xmr_rpc import MoneroWalletRpcEngine


def native_engines() -> list[WalletEngine]:
    return [MoneroWalletRpcEngine()]


def mock_engines() -> list[WalletEngine]:
    return [MockRecoveryEngine(Asset.XMR)]


def all_engines() -> list[WalletEngine]:
    return native_engines() + mock_engines()
