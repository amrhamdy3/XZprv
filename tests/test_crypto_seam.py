# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""The seam: one scheme accepted, the post-quantum ones refused, and no crypto here.

These tests are the checkable form of "ready for the roadmap". The claim they
hold is narrow and true today: Monero mainnet verifies Ed25519, no network
verifies a post-quantum signature, and this module refuses the second rather
than pretending it could be sent.
"""

import io
import json
import re
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from xzprv import crypto
from xzprv.cli import main
from xzprv.engines.mock import MockRecoveryEngine
from xzprv.models import Asset
from xzprv.ui import console

PACKAGE = Path(__file__).resolve().parent.parent / "xzprv"
SEAM_SOURCE = (PACKAGE / "crypto" / "__init__.py").read_text(encoding="utf-8")


class RegistryTests(unittest.TestCase):
    def test_every_scheme_has_an_id_a_name_and_a_source(self):
        for scheme in crypto.all_schemes():
            with self.subTest(scheme=scheme.scheme_id):
                self.assertTrue(scheme.scheme_id)
                self.assertTrue(scheme.name)
                self.assertTrue(scheme.source)
                self.assertTrue(scheme.note)

    def test_statuses_come_from_the_closed_set(self):
        for scheme in crypto.all_schemes():
            self.assertIn(scheme.status, crypto.STATUSES, scheme.scheme_id)

    def test_a_research_scheme_is_accepted_by_no_network(self):
        for scheme in crypto.all_schemes():
            if scheme.status == crypto.STATUS_RESEARCH:
                self.assertEqual(scheme.networks, (), scheme.scheme_id)

    def test_monero_mainnet_accepts_ed25519_and_nothing_else(self):
        accepted = crypto.accepted_by(Asset.XMR)
        self.assertEqual(accepted.scheme_id, "ed25519")
        claiming = [
            scheme.scheme_id
            for scheme in crypto.all_schemes()
            if scheme.accepted and Asset.XMR in scheme.networks
        ]
        self.assertEqual(claiming, ["ed25519"])


class RefusalTests(unittest.TestCase):
    def test_require_returns_the_scheme_when_the_network_accepts_it(self):
        scheme = crypto.require("ed25519", Asset.XMR)
        self.assertIs(scheme, crypto.ED25519)

    def test_a_post_quantum_scheme_is_refused_on_monero_mainnet(self):
        for scheme_id in ("ml-dsa-65", "sphincs+"):
            with self.subTest(scheme=scheme_id):
                with self.assertRaises(crypto.SchemeUnavailable) as caught:
                    crypto.require(scheme_id, Asset.XMR)
                message = str(caught.exception)
                self.assertIn("research-only", message)
                self.assertIn("cannot be used on XMR", message)
                self.assertIn(crypto.RESEARCH_SOURCE, message)

    def test_the_refusal_names_the_consequence_not_just_the_absence(self):
        message = crypto.refusal("ml-dsa-65", Asset.XMR)
        self.assertIn("rejected as invalid", message)

    def test_an_unknown_scheme_is_refused_with_the_ones_this_build_knows(self):
        with self.assertRaises(crypto.SchemeUnavailable) as caught:
            crypto.require("ed448", Asset.XMR)
        self.assertIn("ed25519", str(caught.exception))

    def test_refusal_is_none_for_the_accepted_scheme(self):
        self.assertIsNone(crypto.refusal("ed25519", Asset.XMR))

    def test_plug_in_point_states_what_the_chain_must_change(self):
        point = crypto.plug_in_point()
        self.assertEqual(point["source"], crypto.RESEARCH_SOURCE)
        self.assertGreaterEqual(len(point["chain_side"]), 3)
        self.assertIn("ml-dsa-65", point["refused_today"])
        self.assertIn("sphincs+", point["refused_today"])
        self.assertIn("accepted-by-network", point["wallet_side"])

    def test_describe_says_what_is_accepted_and_what_is_refused(self):
        lines = "\n".join(crypto.describe())
        self.assertIn("Ed25519", lines)
        self.assertIn("refused", lines)
        self.assertIn(crypto.RESEARCH_SOURCE, lines)


class BoundaryTests(unittest.TestCase):
    def test_the_seam_holds_no_cryptography(self):
        forbidden = re.compile(
            r"^\s*(?:import|from)\s+(cryptography|hashlib|hmac|secrets|os|base64)\b",
            re.MULTILINE,
        )
        self.assertIsNone(forbidden.search(SEAM_SOURCE))

    def test_the_console_names_no_signature_scheme(self):
        # The console shows verdicts; it does not decide schemes. Checked on what
        # it produces - its status lines and a whole run - not on its source. If
        # it ever needs to show a scheme, it reads it from this module instead.
        text = "\n".join(console.status_lines())
        text += "\n" + console.collect(
            Asset.XMR, live=False, native_engine=MockRecoveryEngine(Asset.XMR)
        )
        for literal in ("ed25519", "ml-dsa", "sphincs", "signature scheme"):
            with self.subTest(literal=literal):
                self.assertNotIn(literal, text.lower())


class CommandLineTests(unittest.TestCase):
    def test_scheme_command_prints_the_seam(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(main(["scheme"]), 0)
        output = buffer.getvalue()
        self.assertIn("Ed25519", output)
        self.assertIn("refused", output)

    def test_scheme_command_json_is_machine_readable(self):
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            self.assertEqual(main(["scheme", "--json"]), 0)
        payload = json.loads(buffer.getvalue())
        self.assertEqual(
            sorted(item["scheme_id"] for item in payload["schemes"]),
            ["ed25519", "ml-dsa-65", "sphincs+"],
        )
        self.assertIn("plug_in_point", payload)


if __name__ == "__main__":
    unittest.main()
