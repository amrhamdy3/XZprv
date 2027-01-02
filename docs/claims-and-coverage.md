# Claims and coverage: the two lists behind the composite figure

The white paper (`docs/whitepaper.md`) reports one composite figure. Two of its
six rows are lists rather than counts, and this file is those lists, so a reader
can check the numerator instead of trusting it. Measured on `9ad3406` on
2 January 2027; the corrections found by that measurement are applied in this
tree and are marked below.

## 1. The 21 user-facing commands, and which 9 have a green CI run

`python3 -m xzprv --help` lists 21 subcommands. A command counts as run by CI
when a job that runs on every push executes it and the run is green: two of them
in the `test` job (`checks`, `acceptance`, on every Python version) and seven in
the `native` job against a real engine, in `.github/workflows/ci.yml`. The
stricter reading - a real engine only - would count seven, and the column below
says which job proves each one so a reader can apply either.

| # | command | run end to end in CI | where |
| ---: | --- | --- | --- |
| 1 | `checks` | yes | `test` job, every Python |
| 2 | `acceptance` | yes | `test` job, every Python |
| 3 | `live-xmr` | yes | `native`, `--blocks 70` |
| 4 | `live-ringct` | yes | `native` |
| 5 | `live-subaddress` | yes | `native` |
| 6 | `live-seed` | yes | `native` |
| 7 | `live-stagenet` | yes | `native` |
| 8 | `restore-matrix` | yes | `native`, `--blocks 61` |
| 9 | `demo-wrong-offset` | yes | `native` |
| 10 | `address` | no | offline suite only |
| 11 | `receive` | no | offline suite only; driven at library level by `live-stagenet` |
| 12 | `send` | no | offline suite only; driven at library level by `live-stagenet` |
| 13 | `new` | no | offline suite only; driven at library level by `live-seed` |
| 14 | `export-seed` | no | offline suite only; driven at library level by `live-seed` |
| 15 | `restore` | no | offline suite only; driven at library level by `live-seed` |
| 16 | `set-password` | no | offline suite only |
| 17 | `exposure` | no | offline suite only |
| 18 | `support` | no | offline suite only |
| 19 | `scheme` | no | offline suite only |
| 20 | `backup` | no | offline suite only |
| 21 | `ui` | no | the `console` job drives its live path, not the command |

Nine of twenty-one, 42.9%. The twelve without a CI run are not untested: every
one has a test module, and the ones marked "library level" exercise the same
engine calls through the live paths. What they lack is a run that a stranger can
point at and say "this command worked here".

## 2. The 19 documented claims that were checked, and the 2 that failed

Checked on 2 January 2027 against the code, the committed evidence files and the
public GitHub API. The check was not exhaustive: it covered the claims this
paper quotes, not every sentence in `docs/`.

| # | claim | source | result |
| ---: | --- | --- | --- |
| 1 | the suite is 899 tests, 850 pass, 49 skip | `docs/status.md` | held (measured, and `scripts/update_test_count.py --check` passes) |
| 2 | 47 skips need `XZPRV_MONERO_BIN`, 2 need GTK and a display | `docs/status.md` | held (skip reasons counted) |
| 3 | `acceptance` exits 0 on a clean checkout | `docs/status.md` | held |
| 4 | every named check has a stated meaning | `docs/status.md` | held (19 checks print with meanings) |
| 5 | the pinned tarball hashes to `143522112e...f82978` | `ci.yml`, `docs/status.md` | held (downloaded and hashed) |
| 6 | `live-xmr` passes 17 checks | `docs/status.md` | held (17, and the negative control fails) |
| 7 | the matrix runs 14 checks over 12 names, 3 cells proven | `docs/status.md` | held |
| 8 | the matrix run took 54.1 s | `evidence/restore-matrix.json` | held as a capture; a fresh run took 51.0 s |
| 9 | `live-ringct` passes 17 checks in 60.6 s | `evidence/ringct-hidden-spend.json` | held (48.3 s on a fresh run) |
| 10 | `live-subaddress` passes 12 named checks | `evidence/subaddress-recovery.json` | held |
| 11 | the hidden claim run holds 89 receipts, 87 visible and 2 decrypted, 6 controls | `evidence/restore-claim-hidden.json` | held |
| 12 | v0.4.4 is the tagged release at `b37ac43`, published 2 January 2027 with seven files | API | held |
| 13 | the polyseed master run 51113816599 is green on `7150abc` | `docs/restore-matrix.md`, API | held |
| 14 | `two-wallet-legacy.json` is a historical capture, not reproducible | `evidence/README.md` | held |
| 15 | the harness itself needs no third-party packages | `docs/status.md`, `pyproject.toml` | held (`dependencies = []`) |
| 16 | CI covers Python 3.11 to 3.15 | `docs/status.md` | held (five job rows) |
| 17 | the release builds four binaries and runs each on its own machine | `docs/status.md` | held (four platform jobs, run 53290932420) |
| 18 | CI runs **three** jobs on every push | `docs/status.md` line 29 | **failed**: it runs four; `lint` was added in `d50bd69`. Corrected in this tree |
| 19 | the `native` job runs four commands | `docs/status.md` line 29 | **failed**: it runs seven plus both restore-claim runs. Corrected in this tree |

Seventeen of nineteen held when measured, 89.5%. Both failures were in the same
row, and that row is corrected here; the composite keeps the measured 17 of 19
until the next re-measure rather than marking its own fix as a pass.

## 3. The 14 evidence files: thirteen reproducible, one not

| file | reproducible from a clean checkout |
| --- | --- |
| `restore-matrix.json` | yes - `python3 -m xzprv restore-matrix --monero-bin DIR` |
| `ringct-hidden-spend.json` | yes - `live-ringct` |
| `subaddress-recovery.json` | yes - `live-subaddress` |
| `stagenet-send.json` | yes - `live-stagenet` |
| `seed-export-restore.json` | yes - `live-seed` |
| `wrong-offset-demo.json` | yes - `demo-wrong-offset` |
| `restore-claim-live.json` | yes - `scripts/restore_claim_live.py` (needs the backup extra) |
| `restore-claim-hidden.json` | yes - the same script with `--chain ringct` |
| `restore-attestation-demo.json` | yes - `scripts/restore_attestation_demo.py` |
| `restore-claim-demo.json` | yes - `scripts/restore_claim_demo.py` |
| `protocol-generation.json` | yes - `scripts/protocol_generation_demo.py` |
| `suite-slot.json` | yes - `scripts/suite_slot_demo.py` |
| `polyseed-cell-v0.18.5.5.json` | yes - `scripts/polyseed_matrix_cell.py` with the pinned binaries |
| `two-wallet-legacy.json` | **no** - the seed is recorded as a fingerprint only, and the script imports `pycryptonight`, which is in no requirements file |

## 4. Reproduction transcript, 2 January 2027

A clean clone of `9ad3406`, Python 3.10.12, the official Monero v0.18.5.5
binaries (tarball SHA256 `143522112e46ff2a878e96986302da732fa51a34411e4a3a75e75c3775f82978`,
equal to the pin in `ci.yml`), and `requirements/backup.txt` installed with
`--require-hashes`. Wall-clock times as reported by `time`; the committed
evidence files carry the timings of the machines that made them, which differ.

| command | result | wall clock |
| --- | --- | --- |
| `python -m unittest discover -s tests -t .` | 899 tests, 850 pass, 49 skip | 28.4 s |
| the same in a fresh virtualenv with no packages installed | 891 tests, 249 skip (the count depends on what is importable; another run of the same command saw 217 skips) | 23.6 s |
| `scripts/update_test_count.py --check` | passes, prints `measured at 9ad3406` | - |
| `python -m xzprv acceptance` | exit 0, mock 1 pass, native unavailable | 0.1 s warm |
| `python -m xzprv checks` | 19 named checks | - |
| `python -m xzprv live-xmr --blocks 70` | pass, 17 checks | 37.5 s |
| `python -m xzprv restore-matrix --blocks 61` | pass, 14/14, 3 of 4 cells | 51.0 s |
| `python -m xzprv live-ringct` | pass, 17 checks | 48.3 s |
| `python -m xzprv live-subaddress` | pass, 12 checks | 35.4 s |
| `python -m xzprv live-seed` | pass, 18 checks | 28.6 s |
| `python -m xzprv live-stagenet` | pass, 22 checks | 19.7 s |
| `python -m xzprv demo-wrong-offset` | pass, 5 steps | 43.0 s |
| four offline demo scripts | pass | 0.07-1.1 s |
| the Linux binary from v0.4.3 | prints `xzprv 0.4.3+ea3a9ee`, `acceptance` and `checks` run | 1.0 s |

The CI runs cited in the paper: `53279249025` (push on `9ad3406`, eight job rows,
green), `53290932420` (release on `v0.4.4`, green) and `51113816599`
(`polyseed-master` on 22 December 2026, green).
