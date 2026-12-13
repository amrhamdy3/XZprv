# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Wallet engine adapters.

Every adapter states its kind (MOCK or NATIVE) and what it can actually do
today. An adapter that cannot serve a request raises EngineUnavailable rather
than returning placeholder data.
"""

from .base import WalletEngine
from .mock import MockRecoveryEngine
from .xmr_rpc import MoneroWalletRpcEngine
from .zec_native import LibrustzcashEngine

__all__ = [
    "WalletEngine",
    "MockRecoveryEngine",
    "MoneroWalletRpcEngine",
    "LibrustzcashEngine",
]
