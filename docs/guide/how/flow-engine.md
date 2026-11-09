# Flow engine
Features: `flow-engine`

## What it does

Every ticket and review transition of `orch run` is made by orch's built-in flow engine, which follows the ticket and review flow that `orch flow show` prints. The code reports what happened; the engine picks the edge, counts attempts, review rounds, send-backs and escalations, and stores the unit's node. The engine also moves changes, bug batches, mini changes and archives; a refused change-level transition holds the change's epic with a `flow:` reason.

## When it acts

On every ticket and review transition, such as a failed attempt, a review verdict or a send-back. A unit with no outcome yet stays at its node. A cyclic `escalate_to` chain stops at `needs-human` after as many escalations as there are roles.

## What you see

- The stored node in `orch graph` and the status views, as `ticket:<node>` or `review:<node>`.
- A unit held with the reason `flow: no edge for <outcome> at <node>` when no edge fits. The unit keeps its node.
- A `flow refused:` log line once per signature, at most 20 signatures, then one line says `more signatures`.
- A `flow-drift` line of kind `no-rule` in the journal (unless `[general] journal = false`).
- `orch flow drift` groups the journal lines by signature, most frequent first. It takes `--repo DB` and `--format text|json`. It reads only the journal. Exit codes: 0 none (or the journal is off), 1 recorded, 2 unknown repo.

## What you can decide

- Release a refused unit by removing its `needs-human` label; the next pick runs the node's work again.
- File a ticket for the missing edge: the flow definition lacks a transition the code makes. The graph is described in [Flow graph](flow-graph.md); the lines are part of the [Run journal](run-journal.md).
- Nothing to configure: the engine has no key.

## Details

[ADR-0144](../../adr/0144-flow-engine-tickets.md), [ADR-0161](../../adr/0161-flow-engine-changes.md) and the spec `flow-engine`.
