# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The engines this build knows about."""

from __future__ import annotations

from ..models import Asset
from .base import WalletEngine
from .mock import MockRecoveryEngine
from .xmr_rpc import MoneroWalletRpcEngine
from .zec_native import LibrustzcashEngine
from .zec_process import ZecProcessEngine


def native_engines() -> list[WalletEngine]:
    return [
        MoneroWalletRpcEngine(),
        # The chosen ZEC route: the engine runs as a separate process. The
        # librustzcash adapter stays listed so the alternative is visible, and
        # reports itself unavailable rather than pretending.
        ZecProcessEngine(),
        LibrustzcashEngine(),
    ]


def mock_engines() -> list[WalletEngine]:
    return [MockRecoveryEngine(Asset.XMR), MockRecoveryEngine(Asset.ZEC)]


def all_engines() -> list[WalletEngine]:
    return native_engines() + mock_engines()
