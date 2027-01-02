# Security findings and their dispositions

The review of 17 Dec 2026 read the code as an attacker and reported twelve
findings. Seven were fixed at the time or were fixed on main afterwards, which
is what the numbering below leaves: the five remaining are 6, 7, 9, 10 and 11.
This file closes those five, so the list has an end: three are fixed on this
branch with tests that fail without the fix, and two are not defects in this
layer and are recorded here with the reason. Nothing is deleted.

| # | One line | Disposition |
| --- | --- | --- |
| 6 | A send reports the numbers the engine reported | Not a defect here, recorded below |
| 7 | `--trusted-daemon` is decided by the host string | Not a defect, recorded below |
| 9 | Nothing pins the key a container is sealed to | Fixed, `ea2a546` and `995c31b` |
| 10 | The payload bound was checked on seal only, and `open` overwrote its output | Fixed, `f01d3a7` and `9e7dc52`, with later work in `7b3a4d1` |
| 11 | The wallet directory and the engine console log were world-readable | Fixed, `5380978` |

## 6. A send reports the numbers the engine reported

`xzprv/send.py:send` returns the amount, fee, weight and transaction id that
`monero-wallet-rpc` put in its response, and the only number it checks is the
amount, against the request (`send.py:223`). A hostile engine could therefore
report a transfer that never happened. This is not fixable in this layer and it
is not a defect in it: the wallet is the only component that knows what it
built, so a client that did not trust its own wallet's report would have to
verify against a daemon or against the chain, which is what the acceptance
harness does (`docs/acceptance-plan.md`) and what an interactive send cannot do
in the same second. The property is inherent to any RPC client talking to its
own wallet. What bounds it is the trust boundary around the engine: it binds to
loopback only, it authenticates with a credential made up per run that never
appears in argv or a log, and there is one engine per command. An attacker who
can answer as the engine has already replaced the engine.

## 7. `--trusted-daemon` is decided by the host string

`walletd.is_loopback_daemon` compares the host part of the daemon address with a
fixed set of loopback names and never resolves it (`walletd.py:170`). The check
fails in the safe direction: an address that is not written as loopback is not
trusted even when it would resolve to loopback, so the flag can be withheld from
a daemon that deserved it but not granted to one that did not. The one way to
get a remote daemon trusted is to make a loopback name resolve somewhere else,
which means writing the machine's own name resolution, which is already the
ability to run code as that user. Fixing it properly means resolving the name at
every start and requiring every answer to be loopback, which adds a resolution
step and its failure modes to a path that currently has none. The string check
plus the loopback bind is the trade this build makes, and this paragraph is the
record of it.

## 9. Nothing pins the key a container is sealed to

Sealing printed the recipient fingerprint but opening took it on trust, so a
container substituted for the expected one was opened and written out as if it
were the backup you meant to restore. `backup open` now takes
`--expect-fingerprint` and refuses on a mismatch before anything is written, and
it prints the fingerprint of the container it opened so the next open can pin
it. The fingerprint covers both halves of the hybrid key, which is more than
`open_container` checks on its own: that comparison looks only at the
post-quantum half. This does not authenticate the sender and does not say the
contents are the ones you expect; it says the container is sealed to the key you
named.

## 10. The payload bound was checked on seal only, and `open` overwrote its output

`MAX_PAYLOAD` was enforced in `seal` and nowhere else, so `open` read whatever
size of file it was given into memory before deciding anything about it. And
`open` wrote its output with `O_TRUNC`, so a second open silently replaced the
first recovery, which is the copy the file exists to be. `open` now refuses a
container whose size on disk exceeds the largest one this build could have
produced, from a `stat` before the file is read, and `open_container` refuses
the same bound for callers that do not go through the command line. `--force` is
required to write over an existing output. Neither guard says anything about
what is inside a container that is small enough to open.

That bound had a hole of its own, found by the adversarial pass of 2 Jan over 120
cases. It added the version 1 header to the payload for every version, and a
version 2 header is 4,403 bytes larger with the HQC-128 suite, so a suite 2
container this build had just sealed at the top of the range was refused when it
was opened, and the refusal blamed the payload, which was under the limit. The
bound is now taken from the largest header any suite carries, and the parsed
payload is checked against `MAX_PAYLOAD` as well, so the refusal names the thing
that is too large. The same pass found that `open` wrote its output in place: a
write that could not finish left a prefix of the recovery at the path the user
asked for, and with `--force` it destroyed the previous good copy first. The
bytes now go to a temporary file in the same directory and are renamed over the
target only once they are all written and synced, the temporary is removed on
failure, and an `OSError` is printed as a refusal rather than a traceback. A
container path that is a directory is refused in the same one line as a key path
that is one. The tests are in `tests/test_backup_open_guards.py`,
`tests/test_backup_file_modes.py` and `tests/test_backup_messages.py`.

## 11. The wallet directory and the engine console log were world-readable

`walletd.start` created the wallet directory with the system default mode, which
is `0o755` on a normal machine, and opened the engine's console log with the
default `0o644`, so any account on the machine could list the directory and read
a log that records every request the engine served. Both are now created
owner-only, `0o700` and `0o600`, and an existing console log is tightened when
it is reopened. A directory the caller pointed at that already existed is left
with the mode it had, because it may not be ours to change. Wallet files
themselves are written by `monero-wallet-rpc` and are not touched here.

The tests that hold these three fixes are `tests/test_backup_open_guards.py` and
`tests/test_walletd_file_modes.py`; each of them fails against the code before
the commit that carries the fix.

## The review of 29 Dec 2026

A second pass read the same tree for what a wrong answer costs a person who
holds money in it, rather than for what the code looks like. It found one
defect, in the send path. It is fixed on this branch, with the test that fails
without the fix.

| # | One line | Disposition |
| --- | --- | --- |
| 13 | A send that relayed and then timed out waiting said "nothing was sent" | Fixed, `tests/test_send_wait_report.py` |

### 13. A send that relayed and then timed out said nothing was sent

`xzprv send --yes --wait N` relays first and waits for confirmations afterwards.
The wait is `send.confirm`, and when its window closes it raises `SendTimeout`,
which is an `XzprvError`. The command's handler printed "nothing was sent" for
every `XzprvError` a send raised, so a transfer that was already on the network
was reported as one that never happened. The wait also ran before the result was
printed, so the transaction id was never shown either: the two lines a person
would read before sending again both said the payment did not exist.

What it costs: a second transfer of the same amount. The first cannot be
recalled, and nothing in the output said there was a first.

Two things changed. The transfer's own lines, which carry the transaction id and
the relayed state, are printed as soon as the engine returns, before anything
waits. And "nothing was sent" is now printed only for a `SendRefused`, the class
the send path raises before the engine is called; a `SendTimeout` gets its own
message that names the transaction as relayed and says to check the wallet's
history before sending again. Every other error from a send now says nothing
about whether a transaction exists, which is the honest answer for an error that
can arrive after the engine was asked.

`tests/test_send_wait_report.py` holds it. The first two of its five tests fail
against the code before this fix: the timeout case on the "nothing was sent"
line, and the ordering case on the transaction id that was never printed. The
other three hold the paths that already worked, so a later change to the
printing cannot quietly undo them.
