# Threat model

This file is the honest version of "who could hurt this wallet, and what this
code does about it". It is written against the code that exists today, not
against the wallet this project intends to become.

## What is being protected

| asset | where it lives | why it matters |
| --- | --- | --- |
| seed (mnemonic) | only inside the engine boundary: an environment variable the adapter reads, the wallet file the engine creates, and process memory. The adapter takes the seed from an environment variable only, never from a command-line argument, and refuses a seed reference that is not an environment name | anyone with it owns the funds, forever, on every address derived from it |
| spend key | derived inside the engine from the seed; never returned by any adapter method | same as the seed |
| view key | derived inside the engine; used to read history; not exposed by the current adapters | discloses every payment and balance to whoever holds it |
| funds | a wallet the user creates and funds, and the engine's RPC port, which is open only while a command runs and only to a caller holding that run's credential | money the user would lose if either were reached by someone else |
| evidence and logs | `evidence/*.json`, `docs/`, console output | they travel, get pasted into chats and issues, and are read by people who should not learn a seed |

An environment variable keeps the seed out of the process list. On Linux it does
not keep it from the same user's other processes: `/proc/<pid>/environ` is
readable by anything running as that user. The concession is stated in full
under *What hardening cannot be done in a Python process*, because it is one of
the things this code cannot fix, and the model should not read as if it could.

## Who the attacker is

1. **A malicious local process.** Anything else running as the same user: a
   rogue script, a compromised editor extension, a second terminal. It can read
   world-readable files, read `/proc/<pid>/environ` for any process of that user
   on Linux (not only the ones it started), and speak to any loopback port that
   is listening.
2. **A tampered engine or RPC.** A `monerod`/`monero-wallet-rpc` binary that is
   not the one this project pinned, or something else answering on the wallet
   RPC port and replying with plausible but wrong numbers.
3. **A hostile fixture or config.** A fixture file, or a command line, crafted
   so that the harness "passes" against wrong expectations, or so that a secret
   ends up inside a file that gets committed.
4. **Supply-chain tampering.** A dependency, a wheel, or a downloaded binary
   that is not what it claims to be.
5. **Shoulder-surfing and leakage through output.** Seeds, keys or addresses
   appearing on screen, in a log file, in an exception traceback, in a JSON
   evidence file, or in a commit.
6. **A compromised machine.** Root, a kernel attacker, a keylogger, a
   hypervisor. Nothing in this repository defends against this, and the next
   section says so in the same breath as what it does defend.

## Trust boundaries as they exist in the code

```
 fixture JSON  --(validated, no secrets allowed)-->  acceptance harness
                                                        |
                                                        |  WalletEngine interface
                                                        v
                                              engine adapter (xzprv/engines)
                                                        |
                                    env var seed  <-----+
                                                        |
                                                        v
                                          monero-wallet-rpc on 127.0.0.1
                                                        |
                                                        v
                                        monerod --offline (no peers) on 127.0.0.1
```

- **Harness ↔ adapter.** The adapter is the only place a seed is allowed to
  exist. `MoneroWalletRpcEngine.recover` resolves `env:NAME` only, refuses any
  other `seed_ref`, never returns the seed, never logs it, and deletes the
  throwaway wallet file before returning. The snapshot it returns carries
  addresses, balances and history: no key material.
- **Adapter ↔ wallet RPC.** Loopback only, and the adapter refuses a non-loopback
  endpoint. The engine requires HTTP digest authentication on every call, with a
  fresh random credential per run, given to it in a file only this user can read
  rather than on the command line. The file is deleted as soon as the engine has
  read it.
- **Chain ↔ world.** `monerod` runs with `--offline` and `--no-igd`, on random
  loopback ports, with `--hide-my-port`. There are no peers and no route to any
  public network. `--regtest` additionally means no public chain at all.
- **UI process.** The console never receives a seed. It starts the same live
  module the CLI uses, in a worker thread, and reads a JSON report. The seed
  lives in the child process's environment for the length of the run.
- **Files that leave the machine.** Evidence JSON and docs contain addresses,
  txids, amounts and timings. They never contain a seed, a key, or a wallet
  password. Fixtures are validated for secret-shaped keys before they load.

## Layers this build can actually implement

Each layer is real only if a test proves it. The test named here is the one that
must fail when the layer is removed.

| layer | what it prevents | test |
| --- | --- | --- |
| seed never leaves the engine boundary | a seed reaching the UI, a snapshot, an evidence file or a log | `tests/test_security_boundaries.py` scans every text file in the repository for seed-shaped lines, PEM private keys, service tokens and password assignments, and asserts that the adapter has exactly one method that returns key material (`reveal_seed`), that only `xzprv/seed.py` calls it, and that a snapshot has no field for one |
| fixtures cannot carry secrets | a fixture committing a seed, spend key or view key | `xzprv.fixtures._find_forbidden_keys` rejects them at load time, covered by `tests/test_fixtures.py` |
| no network unless explicitly enabled | a quiet call out to a public node or an analytics endpoint | `tests/test_security_boundaries.py` fails on any `http://` or `https://` address in the package that is not loopback, and `tests/test_no_network_or_secrets.py` fails if the acceptance harness opens a socket at all; the first of those reads URL literals, so a host put together at run time is not caught by it; the live modules bind loopback only and run the daemon `--offline` |
| fail-closed on unexpected engine or RPC responses | a wallet RPC that answers with the wrong nettype, a chain below the RingCT fork, a malformed transfer list | each live module asserts the network it runs on before spending - `fakechain` in `xmr_ringct.py`, the network it was given in `xmr_testnet.py`, `stagenet` in `xmr_demo.py`, `xmr_stagenet.py` and `xmr_seed.py` - and the hard-fork version where the check depends on it, and the engine raises rather than guessing; `tests/test_native_adapters.py` covers the adapter's error paths |
| strict address and amount validation | a payment to a mistyped or hostile address, a fractional amount | addresses and amounts are validated by the engine and by `xzprv.models` (amounts are integers in atomic units, addresses must be non-empty and consistent with the declared set) |
| pinned dependencies and binaries | supply-chain substitution | `pyproject.toml` declares no runtime dependencies; the Monero binaries are pinned by version and SHA256 in `docs/status.md`. Nothing in `xzprv/` computes a hash of them, so that pin is a record of what was used, not a check the code performs; verifying it is a manual step for whoever runs a live test |
| the wallet RPC port belongs to the engine this command started | a process that takes the port between the free-port check and the engine's bind, and answers it instead of the engine | `tests/test_rpc_impostor.py` sends no body and no header until the endpoint has asked for this run's credential, and traces the listening socket back to the engine's own pid. On Linux the port can still be taken: taking it now yields nothing, because the only request that reaches it is an empty POST and the command exits with an error instead of using it. On macOS and Windows there is no `/proc` to trace the socket, so the ownership check is skipped there and the residual exposure there is unchanged: the challenge rule alone is what stands between an impostor and the request that follows it |
| `make security` | any of the above silently regressing | runs the secret scan, the boundary tests and the full unit suite in one command |

## What hardening cannot be done in a Python process

These are stated because claiming them would be a lie:

- **Memory zeroization.** Python cannot guarantee that a seed is erased from
  memory. Strings are immutable and copied freely; the interpreter, the garbage
  collector, and the OS may keep copies in swap or in a core dump. The adapters
  clear the variable and drop the reference, which lowers exposure and proves
  nothing about what remains in RAM.
- **The environment is not private from the same user.** The adapter hands the
  seed to the engine in an environment variable, which keeps it out of the
  process list. On Linux it does not keep it from the user's other processes:
  `/proc/<pid>/environ` is readable by any process running as the same user,
  whether or not it started the target, and the kernel's ptrace restriction
  (`/proc/sys/kernel/yama/ptrace_scope`) does not cover it. The seed is therefore
  readable by a same-user process for as long as the engine runs, and choosing
  an environment variable over a command-line argument narrows that window to
  the run instead of closing it. Windows has the same read for a process of the
  same user under the default process permissions; macOS needs root or a target
  built to be debuggable. This file states the Linux case with its path and its
  sysctl because that is the one this repository can check.
- **Side channels.** Timing, cache and power analysis are out of reach here.
  The engine's constant-time behaviour is Monero's, not this project's.
- **A compromised OS or hypervisor.** Root, a keylogger, a malicious kernel, or a
  hostile VM reads the seed no matter what this code does.
- **The wallet RPC as a trust boundary.** The engine runs only while a command
  is running: it is started when the command needs it and stopped when the
  command ends, including when the command fails. While it is up it requires
  HTTP digest authentication with a fresh random credential per run, and that
  credential is written to a file only this user can read rather than passed on
  the command line, where every process could see it in the process list. The
  file is deleted as soon as the engine has read it, so the credential exists on
  disk for about a second per run.
  If the process that started the engine is killed outright, SIGKILL included,
  the kernel sends the engine SIGTERM when its parent dies (`PR_SET_PDEATHSIG`),
  so the engine does not outlive the command and the port closes with it. If the
  kill lands in the moment before the engine has read its credential, the file
  can survive it; the next command deletes a stale one before writing its own.
  That closes the port to other users and to anything that cannot reach this
  process's memory. It does **not** close it to a process running as the same
  user: such a process can read the credential out of this process's memory, or
  read the file in the moment it exists, if it looks at the right time. The
  honest statement is that this is authentication against other users and
  remote callers, not against a local attacker who already runs as you.
- **A malicious engine binary.** If the pinned `monero-wallet-rpc` is replaced by
  something that reports a false balance, this project detects it only when the
  chain disagrees. Pinning plus hash checking narrows that window; it does not
  close it.

## What this raises and what it does not

The layers above make the obvious failures loud: a seed cannot be committed
through a fixture, a snapshot cannot carry key material, a run cannot quietly
reach the internet, and a chain that is not what the run expects stops the run
instead of producing a green tick. That is a higher bar than a prototype that
does none of it.

It does not make the wallet hack-proof. It does not protect funds on a machine
an attacker already controls, it does not make Python's memory handling safe for
secrets, and it does not replace an audit. Anyone reading this should treat the
project as a test prototype that keeps its boundaries honestly, not as a wallet
that is safe to hold real money.
