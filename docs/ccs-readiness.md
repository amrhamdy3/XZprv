# CCS readiness

The proposal is drafted at `ccs/amr-hamdy-xzprv-pq-wallet-hardening.md`. It has
not been submitted, and it is not submittable yet: `date:` and the payouts are
empty because they are Amr's decisions, not mine. The file in this repository
still carries the earlier three-milestone figures (an amount of 260 XMR and funds
of 104, 104 and 52); the proposal being prepared is 16 XMR over two milestones of
8 each, at 210 hours, so the draft has to be rewritten to that shape before it is
submitted.

Checked on 15 Dec 2026 against:

- <https://ccs.getmonero.org/what-is-ccs/> (rules and expectations)
- <https://ccs.getmonero.org/how-to-ccs/> (submission process and front matter)

## What is already in the file

- the front matter in the exact shape the CCS template requires: `layout: fr`,
  title, author, date, amount, three milestones with `name`, `funds`, `done`,
  `status: unfinished`, and three payouts left empty;
- the body: what the proposal is, who does the work, why it matters for Monero,
  the three milestones with projected timelines, what it does not claim, and an
  expiration clause;
- no donation address anywhere, which is a hard CCS rule (rule 5 for proposers);
- MIT at every stage, which the rules require (rule 4 for proposers).

## What is still missing

1. **The amount, and the milestones it is split across.** The proposal being
   prepared is 16 XMR over two milestones of 8 each, at 210 hours; the draft in
   this repository still reads `amount: 260` with three milestones of 104, 104 and
   52, and has to be rewritten to the two-milestone shape. The number is Amr's
   decision and nothing in the repository can supply it, so it needs his word
   before submission.
2. **The date.** `date:` is filled at submission, in the CCS's own format
   (`January 31, 2019`).
3. **His confirmation of scope and timeline.** The three milestones and the
   three-month / three-month / six-month projection are a draft. He is the one
   committing the time.
4. **A GitLab account on Monero's instance** (repo.getmonero.org) and a fork of
   `monero-project/ccs-proposals`. Neither exists as far as this repository
   knows.
5. **A decision on funding partly-completed work.** Milestone 1 is a review of
   work that already exists and milestone 2 builds on it. The CCS allows work to
   start before a proposal is funded (rule 6 for proposers), but donors will ask
   why they are paying for something already written. The proposal answers it by
   funding the review and the mobile build, not the format work, and Amr should
   be ready to say that in the discussion.

## How it gets submitted, when he says go

1. Fork `monero-project/ccs-proposals` on repo.getmonero.org and make a branch.
2. Add `amr-hamdy-xzprv-pq-wallet-hardening.md` at the root of the fork, with the
   contents of `ccs/amr-hamdy-xzprv-pq-wallet-hardening.md`, once `date:`,
   `amount:` and the three `funds:` fields are filled.
3. Open a merge request whose title is exactly the front matter's `title`, and
   whose description is the proposal body below the second `---`.
4. Expect discussion on the merge request, and answer it there. The Core Team
   merges when it judges the community has reached loose consensus.

## What a reviewer of this repository should check

`docs/f-droid.md` is the parallel gap list for the Android part of milestone 2.
It records that no Android build is on `main`, and that the `android-vault`
branch carries an experimental one, tagged `android-v0.1.1`, which seals and
opens files and is not a wallet. If that work is funded, milestone 2 starts from
that branch rather than from nothing.
