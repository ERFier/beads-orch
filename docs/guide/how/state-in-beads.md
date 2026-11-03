# State in Beads

Features: `state-in-beads`

## What it does

orch keeps the state that several orch processes or tools must agree on (attempts, review rounds, send-backs, replans, history, findings, branch) in the ticket's Beads metadata, under one key `orch`. `state.json` stays as the local copy. The owner of a running ticket is not in that record: Beads keeps it as the ticket's assignee (the claim, `orch-<12 hex>`).

## When it acts

Each time orch saves a ticket's state. The write to Beads happens after the local save, outside the lock, and a failed write never stops the loop.

## What you see

- `bd show <id> --json` shows a metadata key `orch` with JSON text. orch writes no other key.
- When the copies differ, orch merges them with checks: Beads restores a missing local record; counters only go up; a branch is taken only if valid and it belongs to the ticket; history, findings and send-back data stay local once the local record has history.
- A ticket with no Beads record keeps its local copy, which is written at the next change.

## What you can decide

Nothing to configure: the mechanism is always on. Keep `state.json` in the workspace; it stays the local copy and the place for per-host data. The commands that read the state, such as `orch status`, are in [CLI](../../reference/cli.md). Settings of related mechanisms are in [Configuration](../../reference/configuration.md).

## Details

[ADR-0081](../../adr/0081-state-in-beads.md) (state in Beads, with the full merge rules) and the [shared-state spec](../../../openspec/specs/shared-state/spec.md).
