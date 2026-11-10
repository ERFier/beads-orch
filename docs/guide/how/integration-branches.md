# Integration branches
Features: `integration-branches`, `gate-scope`

## What it does

With integration branches, the tickets of one change are merged into one change branch, and only that branch is merged into the base branch after approval. orch merges outside your checkout, so your working tree is untouched. Every change gets one change security review of its whole diff before its archive and change merge, whatever its labels (an empty `general.security_review_role` turns it off) (see [Threat modelling](threat-modelling.md)).

## When it acts

When a repo sets `integration_branches = true`. Each unit merges into the change branch with its own gate, which uses `integration_test_command` when set; the final merge into the base branch runs the full gate (`test_command`, with its usual fallback).

## What you see

- A change branch per change and one review for it.
- On a merge conflict with the base, one resolution ticket with orch's own text, worked by the `integration_conflict_role` role with the `merge-resolver.md` prompt.
- When the epic's close fails after a change merge, the next pass closes it, publishes the merge events once and deletes the integration branch.
- A bug batch is one change with its own merge, so it can wait for a change slot (`max_changes`, see [Change pipeline](change-pipeline.md)); its members start once it is granted. A mini change takes a slot at once, even over the limit.
- `orch status` lists every change unit under `Changes:`, the same units `Changes in flight:` names. The first column is the change branch: `-` when the unit has none yet, and a change that is `not planned yet` has no plan, so no branch.

## What you can decide

- `integration_branches` turns it on; `integration_test_command` sets the gate of merges into the change branch.
- `integration_conflict_role` turns on conflict resolution by an agent; unset, a conflict waits for you.
- Keys: [Configuration](../../reference/configuration.md).

## Details

[ADR-0019](../../adr/0019-integration-branches-and-merges-outside-the-checkout.md), [ADR-0038](../../adr/0038-integration-conflicts.md) and the specs [change-integration](../../../openspec/specs/change-integration/spec.md) and [integration-conflicts](../../../openspec/specs/integration-conflicts/spec.md).
