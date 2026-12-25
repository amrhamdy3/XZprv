# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The console's wiring, checked by behaviour and without GTK.

The console's decisions live in ``xzprv.ui.console``, which imports no GTK, so
these tests call it instead of reading ``xzprv/ui/app.py`` as text. Each one
holds a property the source greps used to stand in for: a status line comes from
the engine it names, the console invents no engine state, the headless path says
what it says and exits 2, and the disclosure section is printed under every run.
"""

import unittest

from xzprv.engines.base import WalletEngine
from xzprv.engines.mock import MockRecoveryEngine
from xzprv.engines.registry import all_engines
from xzprv.models import Asset, EngineKind
from xzprv.ui import console


class StubEngine(WalletEngine):
    """An engine whose state is only what it says, so the line can be checked."""

    def __init__(self, engine_id: str = "stub://xmr", usable: bool = True, reason: str = "stub reason") -> None:
        self.engine_id = engine_id
        self.asset = Asset.XMR
        self.kind = EngineKind.NATIVE
        self.usable = usable
        self.reason = reason

    def capabilities(self):
        return {}

    def available(self):
        return self.usable, self.reason

    def recover(self, fixture):
        raise AssertionError("a status check must not recover through the engine")


LIVE_RESULT = {
    "nettype": "testnet",
    "daemon_version": "0.18.1.0-release",
    "chain_tip": 84,
    "coinbase_rows": 84,
    "chain_total_piconero": 1477693850273162,
    "spend": {
        "sent_piconero": 139736884376890,
        "fee_piconero": 10115623110,
        "change_piconero": 309000000000,
    },
    "expected": {"spendable_piconero": 300052198556777},
    "report": {
        "checks": [{"name": "primary_address_recovered", "ok": True, "detail": "recovered"}],
    },
    "status": "pass",
    "negative_control": {"status": "fail", "failed_checks": ["balance_total_matches"]},
}


def live_runner(binary, *, blocks, verify_control):
    return LIVE_RESULT


def refusing_runner(binary, *, blocks, verify_control):
    raise AssertionError("no live run may start without XZPRV_MONERO_BIN")


class StatusLineTests(unittest.TestCase):
    def test_every_status_line_comes_from_the_engine_list(self) -> None:
        lines = console.status_lines()
        self.assertEqual(list(lines), [engine.engine_id for engine in all_engines()])
        self.assertEqual(len(lines), len(all_engines()))

    def test_a_status_line_is_the_engine_s_own_words(self) -> None:
        for usable in (True, False):
            with self.subTest(usable=usable):
                engine = StubEngine(usable=usable, reason="a reason only this engine knows")
                line = console.status_line(engine)
                self.assertTrue(line.startswith("XMR  stub://xmr (native): "), line)
                self.assertIn("a reason only this engine knows", line)
                self.assertIn("available - " if usable else "unavailable - ", line)

    def test_a_new_engine_appears_without_editing_the_console(self) -> None:
        lines = console.status_lines([StubEngine("extra://xmr", False, "not here")])
        self.assertEqual(list(lines), ["extra://xmr"])
        self.assertIn("not here", lines["extra://xmr"])

    def test_no_status_line_is_hardcoded(self) -> None:
        text = "\n".join(console.status_lines())
        for phrase in ("needs a decision", "not integrated - "):
            self.assertNotIn(phrase, text, f"hardcoded console text: {phrase}")
        for engine in all_engines():
            _, reason = engine.available()
            self.assertIn(reason, console.status_line(engine))


class HeadlessTests(unittest.TestCase):
    def test_the_headless_path_prints_what_it_prints_and_exits_2(self) -> None:
        lines = console.no_display_message(RuntimeError("cannot open display"))
        self.assertEqual(len(lines), 3)
        self.assertIn("no display available", lines[0])
        self.assertIn("cannot open display", lines[0])
        self.assertEqual(console.NO_DISPLAY_EXIT, 2)


class RunTextTests(unittest.TestCase):
    def collect(self, live: bool = False, **kwargs) -> str:
        return console.collect(
            Asset.XMR,
            live,
            native_engine=MockRecoveryEngine(Asset.XMR),
            **kwargs,
        )

    def test_the_disclosure_section_is_printed_with_every_run(self) -> None:
        text = self.collect()
        self.assertIn("DISCLOSURE CHECK", text)
        self.assertIn("view key", text)

    def test_the_run_reports_both_engines(self) -> None:
        text = self.collect()
        self.assertIn("NATIVE ENGINE", text)
        self.assertIn("SYNTHETIC ENGINE", text)

    def test_the_live_section_is_formatted_from_the_current_run_shape(self) -> None:
        text = self.collect(
            live=True,
            environ={"XZPRV_MONERO_BIN": "/nonexistent"},
            live_runner=live_runner,
        )
        self.assertIn("primary_address_recovered", text)
        self.assertIn("expected spendable from the chain: 300052198556777 piconero", text)
        self.assertIn("verdict: PASS", text)

    def test_a_live_run_without_the_binary_says_so_and_runs_nothing(self) -> None:
        text = self.collect(live=True, environ={}, live_runner=refusing_runner)
        self.assertIn("unavailable: XZPRV_MONERO_BIN is not set", text)

    def test_a_failed_run_is_one_line_and_not_a_traceback(self) -> None:
        text = console.failure_text(ValueError("the fixture is gone"))
        self.assertEqual(text.count("\n"), 1)
        self.assertIn("the check did not finish: ValueError: the fixture is gone", text)


if __name__ == "__main__":
    unittest.main()
