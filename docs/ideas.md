# Ideas

The ideas behind orch, one short paragraph each. Every paragraph says why and links to the decision that holds the detail. [Decisions](decisions.md) lists them all in order, starting with [ADR-0004](adr/0004-stdlib-only-applies-to-the-runtime-package.md).

## Dispatch

One ticket at a time per repo would waste a machine, and unordered dispatch would let new work bury reviews. orch picks by expedite rank, then review before rework before new work, caps work in flight, and runs jobs in a worker pool with limits. See [ADR-0021](adr/0021-dispatch-order-wip-limit-and-expedite.md) and [ADR-0046](adr/0046-parallel-dispatch.md).

## Gates

An agent's word that it is done is not evidence. orch's own code runs the ticket's `TEST:` line and the full suite, decides pass or fail, and reuses or reruns results only by fixed rules. See [ADR-0011](adr/0011-gate-setup-and-gate-shell.md) and [ADR-0013](adr/0013-gate-stages-reuse-and-rerun.md).

## Review

The agent that wrote a change is the worst judge of it. A review ticket goes to a different role, and the roles can come from a different model family. See [ADR-0027](adr/0027-role-catalog-and-cross-family-review.md) and [ADR-0036](adr/0036-review-quality.md).

## Approvals

Merging is the step you cannot take back, so a human decides it unless a rule you wrote says a change is clear. A risk score sorts the rest. See [ADR-0024](adr/0024-approval-policy-and-risk-score.md).

## Integration branches

A change of many tickets should land as one unit. Its tickets merge into an integration branch, orch merges the branch by a compare-and-swap ref update and never runs `git merge` in a checkout it does not own. See [ADR-0019](adr/0019-integration-branches-and-merges-outside-the-checkout.md).

## Ranking

A backlog is too long to choose from by eye. A ranking role orders the candidates into batches and you pick, at an autonomy level you set. See [ADR-0025](adr/0025-candidate-ranking.md).

## Pipeline

Proposing, planning, releasing and restarting are the same steps for every change. A per-repo pipeline runs them in order and holds on one ticket when a step fails. The release never pushes. See [ADR-0026](adr/0026-change-pipeline.md).

## Office hours

A laptop is not a server around the clock. A machine-local schedule changes the worker count and priority by time of day and can hold new work. See [ADR-0045](adr/0045-office-hours.md).

## Parallel runs

Waiting for one agent while others could run wastes hours. One scheduler thread offers work to a pool of workers, and keys keep two jobs from owning one ticket or branch. See [ADR-0046](adr/0046-parallel-dispatch.md).

## Secrets

A token in `orch.toml` ends up in a repo. A reference names where the secret lives, an environment variable or the optional keyring, and orch resolves it only when it needs it. See [ADR-0035](adr/0035-secrets.md).
