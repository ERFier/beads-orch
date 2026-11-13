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

- `general.max_attempts`: agent attempts (work, plan and replan runs) before escalation.
- `general.timeout_s`: seconds an agent or gate may run.
- `general.max_replans`: completed replans before a human stop.
- `general.max_sendbacks`: red or timed-out merge gates before a human stop.
- `general.max_conflict_sendbacks`: base-conflict send-backs before a human stop.
- All five are in [Configuration](../../reference/configuration.md). Answer a stopped ticket with `orch answer`, listed in [CLI](../../reference/cli.md).

A plan or replan run that ends without a result file (provider, auth or quota error, crash) is retried like a work run, within `general.max_attempts`. When the tool reports a quota or auth error, the provider pause applies first. Once those attempts are used up, orch writes no replan ticket: the ticket gets `needs-human` with the cause `no result file: <last output line>`. The last output line is the last non-blank stderr line, or the last stdout line if stderr is empty, and the cause is just `no result file` if there is neither. A plan that returns status `failed` still goes to `needs-human` with its summary.

Base conflicts have their own budget, so they do not use up `max_sendbacks`. Releasing a ticket (removing `needs-human`) renews a used-up send-back budget.

## Details

[ADR-0006](../../adr/0006-loop-safeguards.md) (loop safeguards), [ADR-0018](../../adr/0018-send-back-integrity.md) (send-backs) and [ADR-0157](../../adr/0157-conflict-sendback-budget.md) (conflict budget).
