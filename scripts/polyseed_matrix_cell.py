#!/usr/bin/env python3
# Copyright (c) 2026 Amr Hamdy
# SPDX-License-Identifier: MIT

"""Fill the matrix's polyseed cell against a polyseed-capable engine.

The matrix's polyseed row records a refusal when the engine it is given cannot
read a 16-word phrase: the pinned release v0.18.5.5 answers one with
"Electrum-style word list failed verification". A build of monero master does
read the format, and this script is how the matrix's own cell is run against it,
on a private chain, without the stagenet harness the other cells use.

It starts monerod on a regtest chain (nettype "fakechain"), offline, at fixed
difficulty 1, and hands that chain to ``xzprv.live.xmr_matrix.cell_polyseed``.
The cell is the matrix's, not a copy of it: the same restore, the same checks,
the same comparison against the chain, and the same refusal recorded when the
engine cannot read the phrase. A second implementation of the cell here would
be a second thing to keep true.

The address the chain is paid comes from a decoder that is not this engine
(``--decoder`` or ``--decoder-json``). Without one the cell falls back to the
engine's own reading of the same phrase, and the report says so in ``proof``:
that shape shows the engine is consistent with itself and does not show that the
16 words derive the address. ``--require-decoder`` turns the fallback into a
failure, which is how the CI job runs once a decoder exists.

Three outcomes, and only one of them is a pass:

  skipped  the engine cannot read a 16-word phrase. The report carries the
           engine's exact refusal. Nothing was proven and nothing was broken.
  pass     the engine read the phrase, restored it into a fresh wallet, and every
           chain comparison matched.
  fail     the engine read the phrase and a comparison did not match, or the cell
           could not run at all.

Exit 0 for skipped and pass, 1 for fail, so an engine that starts reading
polyseed turns this job red if the restore does not hold up. ``--require-decoder``
makes a pass without a decoder an exit 1 as well.

    XZPRV_MONERO_BIN=/path/to/monero \\
        python3 scripts/polyseed_matrix_cell.py --json-out polyseed-matrix.json
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from xzprv.live import polyseed_evidence, xmr_matrix  # noqa: E402
from xzprv.live.xmr_testnet import ChainFacts  # noqa: E402

BLOCKS = xmr_matrix.POLYSEED_BLOCKS
COINBASE_MATURITY = 60


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


AUTH: str | None = None


def rpc(port: int, method: str, params: dict | None = None, path: str = "/json_rpc", timeout: float = 30.0, auth: bool = False) -> dict:
    body = json.dumps({"jsonrpc": "2.0", "id": "0", "method": method, "params": params or {}}).encode()
    headers = {"Content-Type": "application/json"}
    if auth and AUTH:
        headers["Authorization"] = "Basic " + base64.b64encode(AUTH.encode()).decode()
    request = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=body, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if "error" in payload:
        raise RuntimeError(f"{method}: {payload['error']}")
    return payload.get("result", {})


def wait_for(port: int, method: str, attempts: int = 60, path: str = "/json_rpc") -> dict:
    last: Exception | None = None
    for _ in range(attempts):
        try:
            return rpc(port, method, {}, path=path)
        except Exception as exc:  # noqa: BLE001 - the node or wallet is still starting
            last = exc
            time.sleep(1)
    raise RuntimeError(f"{method} never answered: {last}")


class RegtestChain:
    """The chain the matrix's cell asks for, on a private regtest node.

    ``cell_polyseed`` needs five things from a chain: the two ports, the wallet
    directory, a way to mine to an address, and the coinbase the daemon reports.
    This is those five, over the regtest node this script starts.
    """

    def __init__(self, daemon_port: int, wallet_port: int, wallet_dir: Path) -> None:
        self.daemon_port = daemon_port
        self.wallet_port = wallet_port
        self.wallet_dir = wallet_dir

    def mine(self, address: str, blocks: int, timeout: float = 300.0) -> int:
        rpc(
            self.daemon_port,
            "generateblocks",
            {"amount_of_blocks": int(blocks), "wallet_address": address, "starting_nonce": 0},
            timeout=timeout,
        )
        return self.height() - 1

    def height(self) -> int:
        return int(rpc(self.daemon_port, "get_info")["height"])

    def chain_facts(self) -> ChainFacts:
        tip = self.height() - 1
        facts = ChainFacts(nettype="fakechain", tip=tip, daemon_version="")
        for height in range(1, tip + 1):
            block = rpc(self.daemon_port, "get_block", {"height": height})
            parsed = json.loads(block["json"])
            miner_tx = parsed.get("miner_tx", {})
            amount = sum(int(vout.get("amount", 0)) for vout in miner_tx.get("vout", []))
            facts.coinbase.append(
                {
                    "height": height,
                    "txid": str(block.get("miner_tx_hash") or miner_tx.get("hash") or ""),
                    "amount": amount,
                    "unlock_time": int(miner_tx.get("unlock_time", 0)),
                }
            )
        return facts


def start_chain(monero_bin: str, workdir: Path) -> tuple[subprocess.Popen, subprocess.Popen, RegtestChain, dict]:
    daemon_port, p2p_port, wallet_port = free_port(), free_port(), free_port()
    daemon = subprocess.Popen(
        [
            str(Path(monero_bin) / "monerod"), "--offline", "--regtest", "--fixed-difficulty", "1",
            "--data-dir", str(workdir / "chain"), "--rpc-bind-port", str(daemon_port),
            "--p2p-bind-port", str(p2p_port), "--rpc-bind-ip", "127.0.0.1", "--p2p-bind-ip", "127.0.0.1",
            "--no-igd", "--hide-my-port", "--log-level", "1", "--non-interactive",
        ],
        stdout=open(workdir / "monerod.log", "wb"),
        stderr=subprocess.STDOUT,
    )
    info = wait_for(daemon_port, "get_info")
    wallets = workdir / "wallets"
    wallets.mkdir(exist_ok=True)
    global AUTH
    AUTH = "xzprv:xzprv-probe"
    login_config = workdir / "wallet-rpc.conf"
    login_config.write_text(f"rpc-login={AUTH}\n")
    login_config.chmod(0o600)
    wallet_proc = subprocess.Popen(
        [
            str(Path(monero_bin) / "monero-wallet-rpc"), "--rpc-bind-ip", "127.0.0.1",
            "--rpc-bind-port", str(wallet_port),
            "--daemon-address", f"127.0.0.1:{daemon_port}", "--wallet-dir", str(wallets),
            "--disable-rpc-login", "--trusted-daemon", "--allow-mismatched-daemon-version",
            "--non-interactive", "--log-level", "1",
        ],
        stdout=open(workdir / "wallet-rpc.log", "wb"),
        stderr=subprocess.STDOUT,
    )
    try:
        for _ in range(20):
            try:
                rpc(wallet_port, "get_version", path="/json_rpc", auth=True)
                break
            except Exception:  # noqa: BLE001 - still starting
                if wallet_proc.poll() is not None:
                    raise
                time.sleep(1)
    except Exception as exc:  # noqa: BLE001 - report the log, not a bare refusal
        log = (workdir / "wallet-rpc.log").read_text(errors="replace")
        raise RuntimeError(
            f"monero-wallet-rpc never answered on port {wallet_port}: {exc}; "
            f"exit={wallet_proc.poll()}; first log lines:\n{log[:800]}\n...\nlast log lines:\n{log[-800:]}"
        ) from exc
    chain = RegtestChain(daemon_port, wallet_port, wallets)
    facts = {"nettype": info.get("nettype"), "height": info.get("height")}
    return daemon, wallet_proc, chain, facts


def resolve_decoder(path: str, json_path: str, phrase: str) -> tuple[dict | None, dict]:
    """The address from a decoder that is not this engine, or why there is none.

    Two ways in, because the decoder is somebody else's script: point at it and
    it is run with the phrase, or hand over a JSON report it already wrote. A
    decoder that is absent, that fails, or that names no address is not an
    error here: the cell runs either way and the report says which shape it took.
    """

    note: dict = {"used": False, "name": "", "source": "", "reason": "no decoder was given"}
    decoder: dict = {}

    def address_in(payload: object) -> str:
        if not isinstance(payload, dict):
            return ""
        for key in ("address", "main_address", "monero_address"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        addresses = payload.get("addresses")
        if isinstance(addresses, dict):
            for key in ("mainnet", "main", "primary"):
                value = addresses.get(key)
                if isinstance(value, str) and value.strip():
                    return value.strip()
        return ""

    if json_path:
        try:
            payload = json.loads(Path(json_path).read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001 - a missing or unreadable report is a stated reason
            note.update(source=json_path, reason=f"the decoder report could not be read: {exc}")
            return None, note
        address = address_in(payload)
        name = ""
        if isinstance(payload, dict):
            name = str(payload.get("decoder") or payload.get("name") or "")
            if not address:
                note.update(
                    source=json_path,
                    reason=str(payload.get("reason") or payload.get("note") or "the report names no address"),
                )
        if not address:
            note.setdefault("source", json_path)
            return None, note
        name = name or Path(json_path).name
        note.update(used=True, name=name, source=json_path, reason="")
        built = {"address": address, "name": name}
        if isinstance(payload, dict):
            keys = {
                new: payload[old]
                for old, new in (
                    ("spend_public_key", "spend_public"),
                    ("view_public_key", "view_public"),
                    ("birthday_utc", "birthday_utc"),
                )
                if payload.get(old)
            }
            if keys:
                built["key_material"] = keys
        return built, note

    if not path:
        return None, note

    attempts = ([sys.executable, path, "--phrase", phrase, "--json"], [sys.executable, path, phrase, "--json"])
    last = ""
    for argv in attempts:
        try:
            completed = subprocess.run(argv, capture_output=True, text=True, timeout=300)
        except Exception as exc:  # noqa: BLE001 - the decoder is not this script's to fix
            last = f"{Path(path).name} could not be run: {exc}"
            continue
        if completed.returncode != 0:
            last = f"{Path(path).name} exited {completed.returncode}: {(completed.stderr or completed.stdout).strip()[:300]}"
            continue
        try:
            payload = json.loads(completed.stdout)
        except Exception as exc:  # noqa: BLE001 - an unparseable answer is a stated reason
            last = f"{Path(path).name} printed no JSON: {exc}"
            continue
        address = address_in(payload)
        if not address:
            last = f"{Path(path).name} printed JSON with no address"
            continue
        name = str((payload or {}).get("decoder") or (payload or {}).get("name") or Path(path).name)
        note.update(used=True, name=name, source=path, reason="")
        keys = {
            new: payload[old]
            for old, new in (
                ("spend_public_key", "spend_public"),
                ("view_public_key", "view_public"),
                ("birthday_utc", "birthday_utc"),
            )
            if isinstance(payload, dict) and payload.get(old)
        }
        decoder = {"address": address, "name": name}
        if keys:
            decoder["key_material"] = keys
        return decoder, note

    note.update(source=path, reason=last or f"{Path(path).name} named no address")
    return None, note


def run(monero_bin: str, workdir: Path, decoder: dict | None = None, decoder_note: dict | None = None) -> dict:
    report: dict = {"run": "polyseed matrix cell", "when": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    report["decoder"] = decoder_note or {"used": False, "reason": "no decoder was given"}
    workdir.mkdir(parents=True, exist_ok=True)
    daemon = wallet_proc = None
    try:
        daemon, wallet_proc, chain, facts = start_chain(monero_bin, workdir)
        report["chain"] = facts
        report["engine"] = {"wallet_rpc_version": str(rpc(chain.wallet_port, "get_version").get("version", ""))}
        checks = xmr_matrix.Checks()
        controls = xmr_matrix.Controls()
        detail = xmr_matrix.cell_polyseed(
            chain, checks, blocks=BLOCKS, decoder=decoder, controls=controls
        )
        cell = next(item for item in xmr_matrix.CELLS if item.id == "polyseed-16")
        cell_report = xmr_matrix._cell_report(cell, checks, detail)
        report["cell"] = cell_report
        report["controls"] = controls.as_list()
        report["checks"] = {row["check"]: row["ok"] for row in cell_report["checks"]}
        if cell_report["status"] == "proven":
            report["status"] = "pass"
            report["proof"] = (
                "the address the chain paid came from an independent decoder and the engine reached "
                "it too"
                if decoder
                else "engine only: the address compared with the chain is the engine's own reading of "
                "the same phrase, so this proves consistency and not that the 16 words derive it"
            )
        elif cell_report["status"] == "refusal recorded":
            report["status"] = "skipped"
            report["stop"] = (
                "this engine cannot read a 16-word polyseed, so there is nothing to restore: the "
                "refusal it gave is in the cell's checks, and the matrix's polyseed row stays unproven "
                "for it"
            )
        else:
            report["status"] = "fail"
    finally:
        for proc in (wallet_proc, daemon):
            if proc is None:
                continue
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="fill the matrix's polyseed cell")
    parser.add_argument("--monero-bin", default=os.environ.get("XZPRV_MONERO_BIN", ""))
    parser.add_argument("--json-out", default="")
    parser.add_argument("--workdir", default="")
    parser.add_argument("--decoder", default="", help="a script that decodes the phrase and prints JSON with an address")
    parser.add_argument("--decoder-json", default="", help="a decoder report that already names the address")
    parser.add_argument("--provenance", default="", help="the engine provenance the workflow measured")
    parser.add_argument("--source-proof", default="", help="scripts/polyseed_source_proof.py's report")
    parser.add_argument("--evidence-out", default="", help="write the polyseed-cell evidence file here")
    parser.add_argument(
        "--require-decoder",
        action="store_true",
        help="fail unless the expected address came from a decoder rather than from the engine",
    )
    parser.add_argument(
        "--engine-only",
        action="store_true",
        help="compare against the engine's own reading, for a diagnostic run: the cell cannot be proven",
    )
    args = parser.parse_args(argv)
    if not args.monero_bin:
        print("set XZPRV_MONERO_BIN to the directory holding monerod and monero-wallet-rpc")
        return 2
    workdir = Path(args.workdir) if args.workdir else Path("/tmp/xzprv-polyseed-matrix")
    decoder, decoder_note = resolve_decoder(args.decoder, args.decoder_json, xmr_matrix.POLYSEED_CELL_PHRASE)
    if decoder is None and not args.engine_only:
        # The reference derivation is in the tree, so the default expectation is
        # still not the engine's: a run without a decoder script compares the
        # engine with the derivation the reference build made.
        decoder = dict(xmr_matrix.POLYSEED_CELL_REFERENCE)
        decoder_note = {
            "used": True,
            "name": decoder["name"],
            "source": "xzprv/live/xmr_matrix.py POLYSEED_CELL_REFERENCE",
            "reason": "",
        }
    report = run(args.monero_bin, workdir, decoder=decoder, decoder_note=decoder_note)
    exit_code = 0 if report.get("status") in {"pass", "skipped"} else 1
    if args.require_decoder and not decoder and report.get("status") == "pass":
        exit_code = 1
        report["require_decoder"] = (
            "the cell passed, but no independent decoder named the address: the expectation was the "
            f"engine's own reading ({decoder_note.get('reason') or 'no decoder'}), which does not prove "
            "the cell"
        )
    if args.evidence_out:
        provenance = _load_json(args.provenance) or {}
        engine = provenance.setdefault("engine", {}) if isinstance(provenance, dict) else {}
        if isinstance(engine, dict):
            engine.setdefault("wallet_rpc_version", (report.get("engine") or {}).get("wallet_rpc_version", ""))
        evidence = polyseed_evidence.build(
            cell_report=report.get("cell") or {},
            controls=report.get("controls") or [],
            source_proof=_load_json(args.source_proof),
            provenance=provenance,
            identity={
                "cell_script": "scripts/polyseed_matrix_cell.py",
                "chain": report.get("chain", {}),
                "engine_runtime": report.get("engine", {}),
            },
            chain=report.get("chain"),
            exit_code=exit_code,
        )
        Path(args.evidence_out).write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        report["evidence"] = {"path": args.evidence_out, "status": evidence["status"]["status"]}
    text = json.dumps(report, indent=2)
    if args.json_out:
        Path(args.json_out).write_text(text + "\n", encoding="utf-8")
    print(text)
    if exit_code:
        print(report.get("require_decoder") or "the cell did not pass", file=sys.stderr)
    return exit_code


def _load_json(path: str) -> dict | None:
    if not path:
        return None
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001 - a missing report is stated in the evidence
        return {"missing": f"{path}: {exc}"}


if __name__ == "__main__":
    raise SystemExit(main())
