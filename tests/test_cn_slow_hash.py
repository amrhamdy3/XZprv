# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""cn_slow_hash, held against Monero's published vectors rather than against itself.

Layer: scripts/cn_slow_hash.py exists so this tree can turn a passphrase into the
key offset Monero's wallet applies, without asking the engine. A hash validated
against its own output proves nothing, so every anchor here is a value Monero
published:

* ``tests/data/cn_slow_hash/tests-slow.txt`` - CryptoNight v0, the four vectors
  Monero's own ``tests/hash`` runs against ``cn_slow_hash``;
* ``tests/data/cn_slow_hash/extra-{blake,groestl,jh,skein}.txt`` - the four
  CryptoNight finalizers, 321 vectors each, from the same directory.

Those five files are copied byte for byte from monero-project/monero,
``tests/hash/``; nothing in this tree generated them. The format is Monero's:
``<expected-hex> <data-hex-or-x>``, where ``x`` means the empty input and any
further tokens are ignored (see ``tests/hash/main.cpp`` and ``tests/hash/io.h``).

What this file cannot prove: that Monero's vectors are themselves correct, or
that cn_slow_hash is a good hash. It proves this tree's implementation agrees
with Monero's on every published case, and it fails loudly the moment one stops
agreeing.
"""

from __future__ import annotations

import ast
import concurrent.futures
import importlib.util
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "cn_slow_hash.py"
REQUIREMENTS = ROOT / "scripts" / "requirements-cn-slow-hash.txt"
VECTORS = ROOT / "tests" / "data" / "cn_slow_hash"

# Monero's own counts. A file that loses a line is a test that silently stopped
# checking something, so the count is asserted, not just the matches.
EXPECTED_COUNTS = {
    "tests-slow.txt": 4,
    "extra-blake.txt": 321,
    "extra-groestl.txt": 321,
    "extra-jh.txt": 321,
    "extra-skein.txt": 321,
}


def load_module():
    spec = importlib.util.spec_from_file_location("cn_slow_hash_under_test", SCRIPT)
    if spec is None or spec.loader is None:  # pragma: no cover - import machinery
        raise RuntimeError(f"cannot load {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def read_vectors(name: str):
    rows = []
    for line in (VECTORS / name).read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        expected = parts[0]
        data = parts[1] if len(parts) > 1 else "x"
        rows.append((expected, b"" if data == "x" else bytes.fromhex(data)))
    return rows


def _check_file(name: str):
    """Every vector in one file, in a worker process. Returns (name, mismatches, total)."""
    module = load_module()
    functions = {
        "extra-blake.txt": module.blake256,
        "extra-groestl.txt": module.groestl256,
        "extra-jh.txt": module.jh256,
        "extra-skein.txt": module.skein512_256,
    }
    fn = functions[name]
    rows = read_vectors(name)
    mismatches = []
    for expected, data in rows:
        got = fn(data).hex()
        if got != expected:
            mismatches.append((data.hex() or "x", expected, got))
    return name, mismatches, len(rows)


def _check_slow_vector(item):
    """One cn_slow_hash vector, in a worker process. Returns (expected, got)."""
    expected, data_hex = item
    module = load_module()
    return expected, module.cn_slow_hash(bytes.fromhex(data_hex)).hex()


def _parallel(fn, items):
    """Map fn over items in worker processes, or in this process when that is not
    possible. Each cn_slow_hash takes seconds, so the four vectors and the four
    finalizer files are worth spreading over the cores a runner has."""
    workers = min(len(items), os.cpu_count() or 1)
    if workers > 1:
        try:
            with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as pool:
                return list(pool.map(fn, items))
        except (OSError, RuntimeError, ValueError):
            pass
    return [fn(item) for item in items]


class VectorFileTest(unittest.TestCase):
    """The files themselves: present, and with every line Monero published."""

    def test_the_vector_files_are_whole(self) -> None:
        for name, expected in EXPECTED_COUNTS.items():
            path = VECTORS / name
            self.assertTrue(path.is_file(), f"{name} is missing from {VECTORS}")
            rows = read_vectors(name)
            self.assertEqual(
                len(rows), expected,
                f"{name} holds {len(rows)} vectors, not the {expected} Monero publishes",
            )
            self.assertEqual(len(rows[0][0]), 64, f"{name}'s first vector is not a 32-byte hash")


class FinalizerTest(unittest.TestCase):
    """The four CryptoNight finalizers, each against all 321 published vectors."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module()

    def test_every_finalizer_vector(self) -> None:
        # Monero's skein_hash(256, ...) is Skein-512 truncated to 256 bits, because
        # SKEIN_256_NIST_MAX_HASHBITS is 0 in its skein.c. extra-skein.txt is that one.
        for name, mismatches, total in _parallel(_check_file, list(EXPECTED_COUNTS)[1:]):
            with self.subTest(file=name):
                self.assertEqual(
                    mismatches, [],
                    f"{name}: {len(mismatches)} of {total} vectors disagree, first "
                    f"{mismatches[:1]}",
                )


class SlowHashTest(unittest.TestCase):
    """cn_slow_hash itself, against Monero's four published CryptoNight v0 vectors."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module()

    def test_the_published_slow_hash_vectors(self) -> None:
        rows = read_vectors("tests-slow.txt")
        self.assertEqual(len(rows), 4)
        items = [(expected, data.hex()) for expected, data in rows]
        for expected, got in _parallel(_check_slow_vector, items):
            with self.subTest(expected=expected):
                self.assertEqual(got, expected, "cn_slow_hash disagrees with Monero's vector")


class PrimitiveTest(unittest.TestCase):
    """The two primitives cn_slow_hash leans on, against their own published values."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.module = load_module()

    def test_keccak_256_of_the_empty_string(self) -> None:
        # Monero absorbs with the original Keccak padding (0x01), not SHA-3's 0x06.
        self.assertEqual(
            self.module.keccak_state(b"")[:32].hex(),
            "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470",
        )

    def test_aes_256_against_fips_197(self) -> None:
        key = bytes.fromhex("000102030405060708090a0b0c0d0e0f"
                            "101112131415161718191a1b1c1d1e1f")
        plain = bytes.fromhex("00112233445566778899aabbccddeeff")
        self.assertEqual(self.module.aes_encrypt(plain, key).hex(),
                         "8ea2b7ca516745bfeafc49904b496089")

    def test_aes_128_against_fips_197(self) -> None:
        key = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
        plain = bytes.fromhex("00112233445566778899aabbccddeeff")
        self.assertEqual(self.module.aes_encrypt(plain, key).hex(),
                         "69c4e0d86a7b0430d8cdb78070b4c55a")


class DependencySurfaceTest(unittest.TestCase):
    """The script's dependency surface is a statement in the tree, not a claim."""

    def test_the_script_imports_only_the_standard_library(self) -> None:
        tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name.split(".")[0] for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                imported.add(node.module.split(".")[0])
        outside = sorted(name for name in imported if name not in sys.stdlib_module_names)
        self.assertEqual(outside, [], f"cn_slow_hash imports {outside}, which is not the standard library")

    def test_the_requirements_file_is_installed_by_nothing(self) -> None:
        self.assertTrue(REQUIREMENTS.is_file(), "cn_slow_hash's dependency surface is stated in its own file")
        specs = [
            line for line in REQUIREMENTS.read_text(encoding="utf-8").splitlines()
            if line.strip() and not line.lstrip().startswith("#")
        ]
        self.assertEqual(specs, [], "cn_slow_hash needs no third-party package, and this file says so")
        gate = [ROOT / "pyproject.toml", ROOT / "Makefile"]
        gate += sorted((ROOT / ".github" / "workflows").glob("*.yml"))
        for path in gate:
            if not path.is_file():
                continue
            self.assertNotIn(
                REQUIREMENTS.name,
                path.read_text(encoding="utf-8"),
                f"{path.relative_to(ROOT)} installs cn_slow_hash's requirements, which the package and "
                "the release gate must never do",
            )


if __name__ == "__main__":
    unittest.main()
