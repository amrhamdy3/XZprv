# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Synthetic fixture engine.

This adapter replays the values a fixture declares. It exists so the acceptance
harness, the models and the reporting path can be exercised end to end on a
machine with no wallet engine, no node and no network.

It does not recover anything. Every snapshot it returns is marked
``synthetic=True`` and carries a note saying the values were replayed, so a
mock pass can never be reported as evidence that recovery works.
"""

from __future__ import annotations

from typing import Mapping

from ..errors import EngineError
from ..fixtures import Fixture
from ..models import Asset, EngineKind, WalletSnapshot
from .base import WalletEngine


class MockRecoveryEngine(WalletEngine):
    kind = EngineKind.MOCK

    def __init__(self, asset: Asset, engine_id: str | None = None) -> None:
        self.asset = asset
        self.engine_id = engine_id or f"mock://{asset.value.lower()}"

    def capabilities(self) -> Mapping[str, bool]:
        return {
            "probe": True,
            "recover": True,
            "address_derivation": False,
            "chain_scan": False,
            "sign": False,
            "broadcast": False,
        }

    def available(self) -> tuple[bool, str]:
        return True, "synthetic fixture engine: replays fixture values, no wallet and no network"

    def recover(self, fixture: Fixture) -> WalletSnapshot:
        if fixture.asset is not self.asset:
            raise EngineError(
                f"{self.engine_id} serves {self.asset.value}, fixture is {fixture.asset.value}"
            )
        expected = fixture.expected
        return WalletSnapshot(
            asset=self.asset,
            engine_id=self.engine_id,
            engine_kind=self.kind,
            primary_address=expected.primary_address,
            addresses=tuple(expected.addresses),
            address_balances=tuple(expected.address_balances),
            balance=expected.balance,
            history=tuple(expected.history),
            restore_height=fixture.restore_height,
            synthetic=True,
            notes=(
                "mock adapter: values replayed from the synthetic fixture, not derived from a seed",
                f"fixture {fixture.fixture_id}",
            ),
        )
