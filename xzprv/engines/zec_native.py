# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Zcash engine adapter: librustzcash (zcash_client_backend / zcash_client_sqlite).

The architecture brief found librustzcash to be the engine the maintained ZEC
wallets sit on, and found no maintained pure-Python Zcash wallet engine and no
verified Python binding for librustzcash. So this adapter is a declaration of
intent, not an integration: it reports itself unavailable and raises
EngineUnavailable on recovery. No ZEC library is vendored, wrapped or stubbed
with fake data.
"""

from __future__ import annotations

from typing import Mapping

from ..errors import EngineUnavailable
from ..fixtures import Fixture
from ..models import Asset, EngineKind, WalletSnapshot
from .base import WalletEngine


class LibrustzcashEngine(WalletEngine):
    asset = Asset.ZEC
    kind = EngineKind.NATIVE

    def __init__(self, engine_id: str = "librustzcash") -> None:
        self.engine_id = engine_id

    def capabilities(self) -> Mapping[str, bool]:
        return {
            "probe": False,
            "recover": False,
            "address_derivation": False,
            "chain_scan": False,
            "sign": False,
            "broadcast": False,
        }

    def available(self) -> tuple[bool, str]:
        return (
            False,
            "no verified Python binding for librustzcash and no Python ZEC wallet engine was "
            "found for this project; the ZEC engine needs a decision (bind the Rust library, or "
            "run a separate engine process) before recovery can be implemented",
        )

    def recover(self, fixture: Fixture) -> WalletSnapshot:
        raise EngineUnavailable(
            "ZEC recovery is not implemented: " + self.available()[1]
        )
