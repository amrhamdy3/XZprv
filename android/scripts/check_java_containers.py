#!/usr/bin/env python3
# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Open, with the reference implementation, the containers the Android code sealed.

This is the other half of the interop test. `VaultInteropTest` opens containers
the reference sealed; this script opens containers the Android code sealed, so a
difference between the two implementations fails on whichever side it is on.

    XZPRV_PQ_PATH=/path/to/xzprv-pq python3 scripts/check_java_containers.py \
        build/java-sealed.txt
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


def load_reference():
    path = os.environ.get("XZPRV_PQ_PATH")
    if not path:
        raise SystemExit(
            "set XZPRV_PQ_PATH to a checkout of xzprv-pq on the branch that carries "
            "xzprv_pq/vault.py (vault-ml-kem)"
        )
    sys.path.insert(0, str(Path(path).resolve()))
    from xzprv_pq import encoding, hybrid, vault  # noqa: E402

    return encoding, hybrid, vault


def read_values(path: Path) -> dict:
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        values[key] = value
    return values


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        raise SystemExit("usage: check_java_containers.py <java-sealed.txt>")
    source = Path(argv[1])
    if not source.is_file():
        raise SystemExit(f"no such file: {source} (did VaultInteropTest run?)")

    encoding, hybrid, vault = load_reference()
    values = read_values(source)
    public_key = encoding.decode_kem_public(bytes.fromhex(values["pk_composite"]))

    cases = 0
    while f"case.{cases}.container" in values:
        cases += 1
    if cases == 0:
        raise SystemExit("the file carries no containers")

    vectors_path = (
        Path(__file__).resolve().parent.parent
        / "app" / "src" / "test" / "resources" / "interop-vectors.txt"
    )
    vector_values = read_values(vectors_path)
    secret_key = hybrid.KemSecretKey(
        classical=bytes.fromhex(vector_values["sk_classical"]),
        post_quantum=bytes.fromhex(vector_values["sk_mlkem"]),
        post_quantum_public=bytes.fromhex(vector_values["sk_mlkem_public"]),
    )
    if secret_key.post_quantum_public != public_key.post_quantum:
        raise SystemExit("the containers were sealed to a key this secret key does not match")

    failures = 0
    for index in range(cases):
        kind = int(values[f"case.{index}.kind"])
        expected = bytes.fromhex(values.get(f"case.{index}.plaintext", ""))
        container = bytes.fromhex(values[f"case.{index}.container"])
        try:
            opened = vault.open(container, secret_key, expect_kind=kind)
        except Exception as exc:  # noqa: BLE001 - every refusal is a failure here
            print(f"case {index}: REFUSED by the reference implementation: {exc}")
            failures += 1
            continue
        if opened != expected:
            print(f"case {index}: opened to {len(opened)} bytes, expected {len(expected)}")
            failures += 1
            continue
        described = vault.describe(container)
        print(
            f"case {index}: ok, {described['kind']}, {described['payload_bytes']} bytes of payload, "
            f"{described['container_bytes']} bytes of container"
        )

    print(
        f"{cases - failures}/{cases} containers sealed by the Android code opened with the "
        "reference implementation"
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
