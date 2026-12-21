#!/usr/bin/env python3
# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Run the polyseed cell against the latest published Monero release.

The matrix's polyseed row is filled by a build of master. This is the same cell
aimed at whatever Monero has actually released, so the row can be re-checked the
day a release can read a 16-word phrase, and so that until then the refusal is
recorded instead of guessed at.

Three outcomes, and only one of them is a pass:

  skipped  the release cannot read a 16-word phrase. The report carries the
           engine's exact refusal and the release tag. This is what every
           release so far does, and it is neither a failure nor a pass: nothing
           was proven and nothing was broken.
  pass     the release read the phrase, the full cell ran, and every chain
           comparison matched.
  fail     the release read the phrase and the cell found a mismatch, or the
           cell could not run at all.

Exit 0 for skipped and pass, 1 for fail, so a release that starts reading
polyseed turns this job red if the restore does not hold up.

    XZPRV_MONERO_BIN=/path/to/release/bin \
        python3 scripts/polyseed_release_cell.py \
        --release v0.18.5.5 --json-out polyseed-release.json
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def run_script(name: str, monero_bin: str, json_out: Path) -> tuple[int, dict]:
    """Run a sibling script and read the JSON it wrote, whatever it exited with."""

    script = HERE / name
    if not script.is_file():
        raise SystemExit(f"{script} is missing")
    if json_out.exists():
        json_out.unlink()
    completed = subprocess.run(
        [sys.executable, str(script), "--monero-bin", monero_bin, "--json-out", str(json_out)],
        check=False,
    )
    report: dict = {}
    if json_out.is_file():
        try:
            report = json.loads(json_out.read_text(encoding="utf-8"))
        except ValueError as exc:
            report = {"unreadable": str(exc)}
    return completed.returncode, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="fill the polyseed cell against a published release")
    parser.add_argument("--monero-bin", default=os.environ.get("XZPRV_MONERO_BIN", ""))
    parser.add_argument("--release", default="", help="the release tag this run is testing")
    parser.add_argument("--json-out", default="")
    args = parser.parse_args(argv)

    monero_bin = args.monero_bin.strip()
    if not monero_bin:
        print("set XZPRV_MONERO_BIN to the release's bin directory")
        return 2

    release = args.release.strip() or "unknown"
    out = Path(args.json_out) if args.json_out else Path("polyseed-release.json")
    probe_out = out.with_name("polyseed-engine-release.json")

    report: dict = {"run": "polyseed release cell", "release": release, "engine": monero_bin}

    probe_code, probe = run_script("polyseed_engine_probe.py", monero_bin, probe_out)
    report["probe"] = probe

    if not probe:
        report["status"] = "fail"
        report["reason"] = f"the engine probe exited {probe_code} and wrote no report"
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 1

    if not probe.get("reads_polyseed"):
        report["status"] = "skipped"
        report["reason"] = "this release cannot read a 16-word polyseed, so there is no cell to run"
        report["refusal"] = probe.get("error", "")
        out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))
        return 0

    cell_out = out.with_name("polyseed-release-cell.json")
    cell_code, cell = run_script("polyseed_matrix_cell.py", monero_bin, cell_out)
    report["cell"] = cell
    report["status"] = "pass" if cell.get("status") == "pass" else "fail"
    if report["status"] != "pass":
        report["reason"] = f"the release read a polyseed but the cell exited {cell_code} with status {cell.get('status')!r}"
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
