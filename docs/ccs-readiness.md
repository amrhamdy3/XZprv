# CCS readiness

The proposal is drafted at `ccs/amr-hamdy-xzprv-pq-wallet-hardening.md`. It has
not been submitted, and it is not submittable yet: two of its front-matter fields
are empty because they are Amr's decisions, not mine.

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

1. **The amount, in XMR.** `amount:` is empty, and each milestone's `funds:` is
   empty. This is a money decision and Amr's to make. Nothing in the repository
   can supply it.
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

`docs/f-droid.md` is the parallel gap list for the Android part of milestone 2,
and it says plainly that no Android build exists today. If that work is funded,
milestone 2 starts from nothing rather than from a port.
