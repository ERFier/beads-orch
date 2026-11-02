# ADR-0099: Questions for an answer agent dispatch before new work

Status: Accepted · Date: 2026-11-02 · Ticket `beads-orch-9iu2`

## Context

On 2026-11-02 five questions for the answer agent `opus` waited 3 to 7 hours. They were dispatched as ordinary new work: behind older tickets in `bd ready` order, and from about 05:25 held by the WIP hold, although an answer unblocks work that already started. Nothing was logged, and `orch questions` said "No open questions" because it listed only questions for the human.

## Decision

1. A question ticket whose answerer is an answer agent (`opus`, `system`) is ordered before new work, like a review, and is not held by the WIP hold (`[general] wip_limit`).
2. `orch questions` also lists these questions, or at least counts them ("N waiting for an answer agent"). `orch status` marks them as waiting for the answer agent, not the user.
3. New key `[general] question_wait_minutes`, integer >= 0, default 60. An open agent question older than this is logged once as waiting. `0` switches the log line off. The key is shared (a `shared` class in the key catalog), since 0.47.0. Nothing else changes: the question is not answered, closed or escalated by this key.

## Consequences

- Additive: old `orch.toml` files stay valid; the default only adds a log line.
- Questions for the human are unchanged.
