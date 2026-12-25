# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Regression tests for CLI arguments forwarded to live harnesses."""

import unittest

from xzprv.cli import _forward_live_args, build_parser


class LiveArgumentForwardingTests(unittest.TestCase):
    def test_live_options_forward_in_their_existing_order(self):
        cases = (
            (
                [
                    "restore-matrix",
                    "--monero-bin",
                    "/opt/monero",
                    "--workdir",
                    "/tmp/matrix",
                    "--blocks",
                    "81",
                    "--json-out",
                    "/tmp/matrix.json",
                ],
                [
                    "--monero-bin",
                    "/opt/monero",
                    "--workdir",
                    "/tmp/matrix",
                    "--blocks",
                    "81",
                    "--json-out",
                    "/tmp/matrix.json",
                ],
            ),
            (
                [
                    "demo-wrong-offset",
                    "--monero-bin",
                    "/opt/monero",
                    "--workdir",
                    "/tmp/demo",
                    "--json-out",
                    "/tmp/demo.json",
                ],
                [
                    "--monero-bin",
                    "/opt/monero",
                    "--workdir",
                    "/tmp/demo",
                    "--json-out",
                    "/tmp/demo.json",
                ],
            ),
            (
                [
                    "live-stagenet",
                    "--monero-bin",
                    "/opt/monero",
                    "--workdir",
                    "/tmp/stagenet",
                    "--keep",
                    "--public-node",
                    "node.example:38081",
                    "--json-out",
                    "/tmp/stagenet.json",
                ],
                [
                    "--monero-bin",
                    "/opt/monero",
                    "--workdir",
                    "/tmp/stagenet",
                    "--keep",
                    "--public-node",
                    "node.example:38081",
                    "--json-out",
                    "/tmp/stagenet.json",
                ],
            ),
            (
                [
                    "live-seed",
                    "--monero-bin",
                    "/opt/monero",
                    "--workdir",
                    "/tmp/seed",
                    "--keep",
                    "--json-out",
                    "/tmp/seed.json",
                ],
                [
                    "--monero-bin",
                    "/opt/monero",
                    "--workdir",
                    "/tmp/seed",
                    "--keep",
                    "--json-out",
                    "/tmp/seed.json",
                ],
            ),
            (
                [
                    "live-xmr",
                    "--monero-bin",
                    "/opt/monero",
                    "--blocks",
                    "82",
                    "--no-spend",
                    "--json-out",
                    "/tmp/xmr.json",
                    "--keep",
                ],
                [
                    "--monero-bin",
                    "/opt/monero",
                    "--blocks",
                    "82",
                    "--no-spend",
                    "--json-out",
                    "/tmp/xmr.json",
                    "--keep",
                ],
            ),
            (
                [
                    "live-ringct",
                    "--monero-bin",
                    "/opt/monero",
                    "--blocks",
                    "83",
                    "--decoy-blocks",
                    "41",
                    "--json-out",
                    "/tmp/ringct.json",
                    "--keep",
                ],
                [
                    "--monero-bin",
                    "/opt/monero",
                    "--blocks",
                    "83",
                    "--decoy-blocks",
                    "41",
                    "--json-out",
                    "/tmp/ringct.json",
                    "--keep",
                ],
            ),
            (
                [
                    "live-subaddress",
                    "--monero-bin",
                    "/opt/monero",
                    "--blocks",
                    "84",
                    "--decoy-blocks",
                    "42",
                    "--json-out",
                    "/tmp/subaddress.json",
                    "--keep",
                ],
                [
                    "--monero-bin",
                    "/opt/monero",
                    "--blocks",
                    "84",
                    "--decoy-blocks",
                    "42",
                    "--json-out",
                    "/tmp/subaddress.json",
                    "--keep",
                ],
            ),
        )
        parser = build_parser()

        for argv, expected in cases:
            with self.subTest(command=argv[0]):
                self.assertEqual(_forward_live_args(parser.parse_args(argv)), expected)

    def test_parser_defaults_are_forwarded_in_exact_order(self):
        cases = (
            (["restore-matrix"], ["--blocks", "75"]),
            (["live-xmr"], ["--blocks", "70"]),
            (["live-ringct"], ["--blocks", "70", "--decoy-blocks", "40"]),
            (["live-subaddress"], ["--blocks", "70", "--decoy-blocks", "40"]),
            (["demo-wrong-offset"], []),
            (["live-stagenet"], []),
            (["live-seed"], []),
        )
        parser = build_parser()

        for argv, expected in cases:
            with self.subTest(command=argv[0]):
                self.assertEqual(_forward_live_args(parser.parse_args(argv)), expected)

    def test_empty_optional_values_are_omitted_and_zero_counts_are_kept(self):
        parser = build_parser()
        args = parser.parse_args(
            [
                "restore-matrix",
                "--monero-bin",
                "",
                "--workdir",
                "",
                "--blocks",
                "0",
                "--json-out",
                "",
            ]
        )
        self.assertEqual(_forward_live_args(args), ["--blocks", "0"])

        args = parser.parse_args(
            ["live-ringct", "--blocks", "0", "--decoy-blocks", "0"]
        )
        self.assertEqual(
            _forward_live_args(args),
            ["--blocks", "0", "--decoy-blocks", "0"],
        )

        args = parser.parse_args(
            [
                "live-stagenet",
                "--monero-bin",
                "",
                "--workdir",
                "",
                "--public-node",
                "",
                "--json-out",
                "",
            ]
        )
        self.assertEqual(_forward_live_args(args), [])

        args = parser.parse_args(
            ["live-xmr", "--monero-bin", "", "--json-out", ""]
        )
        self.assertEqual(_forward_live_args(args), ["--blocks", "70"])


if __name__ == "__main__":
    unittest.main()
