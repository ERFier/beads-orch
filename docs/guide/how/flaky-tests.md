# Flaky tests
Features: `flaky-tests`

## What it does

When a gate fails on the code and the repo has a rerun command, orch runs that command once in the same worktree. If the rerun passes, the gate passes and the pass is recorded as flaky. A failure of the environment is never rerun.

## When it acts

Only after a gate failure that orch classifies as a code failure, and only when `gate_rerun` is not empty. A repo without it never reruns.

## What you see

- A `gate_flaky` hook event and a notification naming the ticket, the command and the tests that failed first.
- The flaky pass in the journal, so repeated flakes are countable. For tests that flake again and again see [Flaky debt](flaky-debt.md).
- If the rerun fails too, the ticket's reason holds both output tails.

## What you can decide

- `gate_rerun` is the command, ideally one that reruns only what failed. Leave it empty to turn the rerun off.
- Key: [Configuration](../../reference/configuration.md). The gate itself: [The gate](gate.md).

## Details

[ADR-0013](../../adr/0013-gate-stages-reuse-and-rerun.md) and the spec [acceptance-gate](../../../openspec/specs/acceptance-gate/spec.md), requirements "A failed gate is rerun once when the repo allows it" and "Flaky gate passes are recorded".
