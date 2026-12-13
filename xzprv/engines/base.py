# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The wallet engine boundary.

Split of responsibilities, from the architecture brief:

* the Python application layer owns configuration, node lists, language, UI
  logic and the recovery acceptance harness;
* a wallet engine owns key storage, address derivation, chain scanning,
  shielding and signing.

Nothing in this repository derives keys, encodes addresses, builds
transactions or signs. If a future adapter needs a native library, it wraps
that library; it does not reimplement its cryptography in Python.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Mapping

from ..fixtures import Fixture
from ..models import Asset, EngineKind, WalletSnapshot


class WalletEngine(ABC):
    """One adapter for one asset."""

    engine_id: str
    asset: Asset
    kind: EngineKind

    @abstractmethod
    def capabilities(self) -> Mapping[str, bool]:
        """What this adapter actually implements today, not what it could."""

    @abstractmethod
    def available(self) -> tuple[bool, str]:
        """Return ``(usable_now, reason)``. Must not raise."""

    @abstractmethod
    def recover(self, fixture: Fixture) -> WalletSnapshot:
        """Recover the wallet a fixture describes and return a snapshot."""

    def describe(self) -> dict:
        usable, reason = self.available()
        return {
            "engine_id": self.engine_id,
            "asset": self.asset.value,
            "kind": self.kind.value,
            "available": usable,
            "reason": reason,
            "capabilities": dict(self.capabilities()),
        }
