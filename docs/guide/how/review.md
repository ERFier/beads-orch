# Review
Features: `review`

## What it does

After a worker finishes and the gate passes, orch starts a reviewer agent on the change when the work role configures a `review_role` (a security-review role can take its place where one applies). Without one, the change goes on to merge. In a repo with integration branches, every change gets one change security review before its archive and change merge, whatever its labels (an empty `general.security_review_role` turns it off), instead of a security review per ticket (see [Threat modelling](threat-modelling.md)). The reviewer returns approve or changes-requested findings; orch turns findings into follow-up work for the worker.

## When it acts

After each accepted worker run of a role with a `review_role`, up to `general.max_review_rounds` rounds. A change that is still not approved after the last round goes to a human.

## What you see

- A review ticket per round, with the reviewer's findings as text.
- While a unit awaits human approval, an optional ticket comment with an approval summary; the separate `summary` role writes it, not the reviewer.
- A needs-human stop when the rounds are used up.

## What you can decide

- `general.max_review_rounds` sets the number of rounds.
- `roles.*.review_role` names the reviewer role for a work role.
- `roles.*.cross_family` requires a reviewer from a different model family than the worker.
- The keys are in [Configuration](../../reference/configuration.md).

## Details

[ADR-0027](../../adr/0027-role-catalog-and-cross-family-review.md), [ADR-0036](../../adr/0036-review-quality.md) and the specs [cross-family-review](../../../openspec/specs/cross-family-review/spec.md) and [review-independence](../../../openspec/specs/review-independence/spec.md).
