---
layout: fr
title: XZprv: an audited sealed-backup format, and a mobile build
author: Amr Hamdy
date:
amount: 260
milestones:
  - name: Milestone 1 - Review, test, and fix the sealed-backup format
    funds: 104
    done:
    status: unfinished
  - name: Milestone 2 - An Android build that seals backups, ready for F-Droid
    funds: 104
    done:
    status: unfinished
  - name: Milestone 3 - Documentation, a public review, and six months of maintenance
    funds: 52
    done:
    status: unfinished
payouts:
  - date:
    amount:
  - date:
    amount:
  - date:
    amount:
---

**Superseded draft, kept for the record.** This is not the proposal that was
submitted. The submission is [MR !719](https://repo.getmonero.org/monero-project/ccs-proposals/-/merge_requests/719),
which asks for 25 XMR across three milestones (10 / 8 / 7). The amount of 260 XMR
and the 104 / 104 / 52 milestones in the front matter above are this earlier
draft's, and nothing in them is current. Read `docs/ccs-readiness.md` for what was
submitted and what it still needs.

## What this proposal is about

A Monero user's backup is a file that leaves the machine. Once it is on a disk,
in a cloud folder or in an email, it is a ciphertext somebody else can keep, and
the key that opens it today is X25519, which a machine running Shor's algorithm
would break. A copy taken now can be read later without the owner ever learning
it happened. That is the harvest-now-decrypt-later problem applied to the one
artifact a self-custody user is told to keep forever.

XZprv already implements the fix and has not had it reviewed. A wallet file or a
backup can be sealed to a hybrid key: X25519 with ML-KEM-768 for the key
agreement, HKDF-SHA256 to derive an AES-256-GCM key, and the header authenticated
as associated data. The container is designed so that it opens only when both
halves of the key agreement are broken, so a copy archived today survives an attacker who breaks
X25519 later. The format is specified, the reference implementation is MIT, and
71 tests in `tests/test_backup.py` (the count at `bf182a6`) cover it, including
the case that matters: a container whose classical half has been rewritten with a key the attacker holds
the secret for still does not open.

What it is not: this does not make Monero post-quantum. Monero mainnet authorises a spend with
ring signatures (CLSAG) built on the Ed25519 curve and rejects a transaction
carrying a post-quantum signature, so no wallet can spend with one, and nothing in this proposal changes that. It is a backup format that
works on the network as it exists today.

## Who will do the work

Amr Hamdy, maintainer of XZprv (github.com/amrhamdy3/XZprv and
github.com/amrhamdy3/xzprv-pq). The repositories are public, the history is
public, and the current state is documented in `docs/status.md`.

## Why it matters for Monero

- It protects the backup, not the chain, so it needs no consensus change and no
  coordination with any other wallet. It can ship on its own schedule.
- It is the part of the post-quantum problem a wallet can solve today, and it
  removes the retroactive exposure that a privacy coin suffers worst.
- The work is a specification plus a reference implementation plus a test suite,
  so any other Monero wallet can adopt the container without adopting XZprv.
- Everything is MIT and stays MIT at every stage.

## Milestones and timeline

**Milestone 1 - Review, test, and fix what the review finds.** A reviewer the
community accepts reads the specification and the implementation against each
other, then tests the format the way an attacker would. What comes back is a
written report, and the report is the deliverable:

- every finding, with its severity and what it would let an attacker do;
- for each finding, either the fix applied with the test that now holds it, or
  the stated reason it is not fixed;
- the patch series behind those fixes;
- the test count before and after, and which of the new tests fails if the fix
  is reverted.

The format, the reference implementation and its tests already exist. This
milestone pays to review them and to fix what the review finds, not to write
them again.
Projected: three months.

**Milestone 2 - An Android build that seals backups, ready for F-Droid.** The
current build is a GTK 3 desktop console, so a mobile front end has to be
written against the existing engine boundary rather than ported. Deliverable: an
APK that seals and opens a backup on the device, a tagged release, the Fastlane
metadata, and a build recipe that produces the same APK from the tagged source.
It is submitted to F-Droid only if it meets F-Droid's quality rules, which today
exclude an app that cannot send.
Projected: three months.

**Milestone 3 - Documentation, a public review, and six months of maintenance.**
The specification at a version that another wallet can implement against, the
adoption notes, and six months of handling issues and keeping the build green.
Deliverable: the documentation, and a written status report every two months.
Projected: six months.

Every milestone ends with a written report in the comments of this proposal, as
the CCS rules expect.

## What this proposal does not claim

- Monero mainnet authorises spends with ring signatures (CLSAG) on the Ed25519
  curve and rejects a transaction carrying a post-quantum signature. No wallet
  can send a post-quantum-signed transaction on it, and nothing here offers to.
- Jamtis and zk-STARKs are research in monero-project/research-lab issue 167,
  which sets no date for any of the work it describes. This proposal does not depend on them and does not schedule
  them.
- A quantum random number generator is not part of this proposal and is not a
  security feature; the standard generator is sufficient.

## Expiration

This proposal sets no expiry of its own. If it is funded and the work stops,
undisbursed funds follow the CCS default and return to the Monero General Fund.
The six-month review the milestones describe is this proposer's own undertaking
to report, not a CCS rule.
