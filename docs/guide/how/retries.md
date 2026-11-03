# Retries and replans

Features: `retries-and-replans`

## What it does

When an agent attempt fails, times out or leaves the ticket unfinished, orch tries again. When attempts run out, a replanner rewrites the ticket. When replans and send-backs run out too, orch stops the ticket and asks a human.

## When it acts

After every agent attempt and every failed gate or review: orch counts attempts per ticket, replans per ticket and send-backs per review.

## What you see

- The ticket stays in progress and is picked again while attempts remain.
- After the last attempt a replan ticket appears; the earlier work is kept under a ref the replanner reads.
- Past the limits the ticket gets `needs-human` and a comment saying why. `orch status` lists it.

## What you can decide

- `general.max_attempts`: agent attempts before escalation.
- `general.timeout_s`: seconds an agent or gate may run.
- `general.max_replans`: completed replans before a human stop.
- `general.max_sendbacks`: send-backs before a human stop.
- All four are in [Configuration](../../reference/configuration.md). Answer a stopped ticket with `orch answer`, listed in [CLI](../../reference/cli.md).

## Details

[ADR-0006](../../adr/0006-loop-safeguards.md) (loop safeguards) and [ADR-0018](../../adr/0018-send-back-integrity.md) (send-backs).
