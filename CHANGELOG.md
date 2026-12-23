# Changelog

Entries are written from the commits, grouped by release. XZprv is a test-only
prototype: a release records what the tree does, and carries no support promise.

## v0.4.3 - 22 December 2026

v0.4.3 fixes the polyseed mask salt and the three security findings the December
review left open, and adds the polyseed evidence path, the workflows that run it,
and the documentation that says what it does and does not prove.

### Fixed

- `xzprv/seedformats.py` derived the polyseed passphrase mask with a 15-byte
  salt where upstream uses 16. A wrong salt still yields a stable mask, so
  nothing failed: every polyseed this build encrypted or decrypted produced a
  different secret from the reference implementation. An independent audit of
  the evidence chain found it on 22 Dec 2026, and the fix carries a test that
  holds the mask to the reference. Commit `ecb7d37`.
- `backup open` now pins the container it opens: `--expect-fingerprint` refuses a
  mismatch before anything is written, and the fingerprint of the container that
  was opened is printed so the next open can pin it. Commit `ea2a546`.
- `open` now refuses a container larger than this build could have produced, from
  a `stat` before the file is read, and refuses to write over an existing
  recovery without `--force`. Commits `6d23959`, `9e7dc52`.
- The wallet directory and the engine console log are created owner-only, `0o700`
  and `0o600`, and a console log left by an earlier run is tightened when it is
  reopened. Commit `5380978`.
- Findings 6 and 7 are recorded in `docs/security-findings.md` as not defects in
  this layer, with their reasons. Commit `074d5f7`.

### Added

- `polyseed engine (monero master)` workflow: builds monero master, asks the built
  wallet RPC whether it reads a polyseed, then runs the restore matrix cell
  against a private chain (`scripts/polyseed_engine_probe.py`,
  `scripts/polyseed_matrix_cell.py`). Commits `ae1a409`, `feb5200`, `7150abc`,
  `35e182e`.
- `polyseed release cell` workflow: a weekly run of the matrix cell against the
  latest published monero release, downloaded from getmonero.org with its
  published hash checked. Commits `9c63d87`, `659eb51`, `eaeceff`.
- `scripts/two_wallet_check.py` and `evidence/two-wallet-legacy.json`: the same
  legacy seed derived by two independent implementations. Commit `70c2809`.
- `scripts/polyseed_release_cell.py`: the release-side cell, which reports the
  engine's refusal until a release reads a polyseed. Commit `9c63d87`.
- `CHANGELOG.md`, this file.

### Changed

- `docs/restore-matrix.md`: four cells with what each one proves, and the section
  that explains why no release fills the polyseed cell. Commits `f1f1d5c`,
  `2a77e93`, `c181ab7`, `1ab9b53`, `0c0e643`.
- `docs/status.md`, `README.md`, `QUICKSTART.md`, `docs/security-model.md`: a
  polyseed restore is impossible with any release and proven on a master build;
  v0.4.2 named as the tagged release. Commits `1d446f0`, `8e06012`, `d765e2f`,
  `3fdc474`, `b81d48a`, `c1508b6`, `1269e3a`.
- The matrix cell's JSON prints on the run summary whether the cell passes or
  fails, and the step keeps the cell's exit code. Commits `7150abc`, `35e182e`.
- `docs/restore-matrix.md` cites the green run by link (run 51113816599, monero
  master `83d90c7`) and adds the section on what the workflow proves and what it
  does not; `docs/security-model.md` states the Monero-only scope; `docs/status.md`
  and the `polyseed-master.yml` header name that run and link it. Commits
  `d366379`, `8724cb8`, `dca8794`.
- The workflow header records the runs the cell has been green in. Commit
  `8a22242`.
- Version 0.4.3 in `pyproject.toml` and `xzprv/__init__.py`, and the three places
  that named v0.4.2 as the current release (README, QUICKSTART, docs/status.md)
  now name v0.4.3. This release's own commit.

### Tests

- `tests/test_seedformats.py` names and documents what a wrong polyseed
  passphrase does at the format layer. Commit `8e73786`.

### Evidence

- Run 51113816599 of `polyseed engine (monero master)` on commit `7150abc`: nine
  checks true, status `pass`, on a private regtest chain of 100 blocks. The wallet
  created from a polyseed and the wallet restored from the same 16 words returned
  the same address, the same balance and the same 100 incoming outputs, and all
  three matched what the chain paid.
