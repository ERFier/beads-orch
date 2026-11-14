# Dispatch order
Features: `expedite`

## What it does

Orch picks the next ticket by priority and keeps the review and merge work in progress under a limit. `orch expedite` moves a ticket, a ticket tree or an OpenSpec change to the front.

## When it acts

At every pass of `orch run`, when it chooses what to start. The ranking ticket (role kind `rank`) is never held by the WIP limit and never counted by it. An expedited ticket stays first until it is done or you remove the mark.

## What you see

- `orch queue` lists the tickets in the order orch starts them.
- `orch status` shows expedited work and the work in progress against the limit, for example `in review 2, queued for merge 1, new running 1, limit 2: new work held`. With expedited work it adds `expedite reorders only; other work still starts`.
- A ranking ticket starts even while `new work held` shows; it is not new work for the limit.
- `orch queue --all` gives the reason, for example `new work waits: 1 in review, 1 queued for merge (+1 merging, not counted), 1 new running, wip_limit 2`.

Where an expedited unit waits on its way to the base branch:

| Wait | Expedited unit |
|---|---|
| Candidate ranking | Goes to the front: an expedited candidate in no batch requests a ranking; the ranking ticket is never held by `wip_limit`. |
| `propose` | Goes to the front: `propose` takes the expedited batch first, and a waiting plan yields the run. |
| Change-slot wait | Skips it. |
| WIP hold | Skips it: expedited tickets are exempt. |
| Job slots (`max_parallel`) | Goes to the front: expedited tickets dispatch first. It does not preempt a running job. |
| Gate slots (`max_gates`, gate CPU share) | Waits as before. A gate slot frees within one gate run. |
| Drain | Waits: a drain starts no new work, expedited or not, outside a change that already holds a slot; see [Drain](drain.md). |
| Merge queue | Goes to the front of its queue. It does not interrupt a running merge. |

## What you can decide

- `general.wip_limit` caps the work waiting for review and merge; tickets in review, queued for merge and running new work must stay below it, or new work waits. Gates waiting for capacity count too, except the first of each target branch; while one counts, tickets of a started change wait as well. The ticket being merged right now does not count. Raise it to start more; `0` turns it off.
- `wip_limit` does not apply to ranking tickets.
- `orch expedite <id>` puts work first (an expedited, unranked candidate also requests a ranking); `orch unexpedite <id>` takes the mark away.
- A change ticket takes the expedite mark of its candidates and passes it on to its tickets: [Flag propagation](flag-propagation.md).
- Cross-change waits: planning adds no wait that closes a cycle or makes the earlier change wait for a later one; it logs the tickets, path and chain.
- Deadlock alarm: if open in-flight tickets exist, none can start, nothing runs and no question is open for 10 minutes, orch notifies `no work can start: dependency cycle <ids>` (or `all open tickets blocked by <ids>`) and sets `needs-human` on one ticket.
- The key is in [Configuration](../../reference/configuration.md), the commands `expedite`, `unexpedite` and `queue` in [CLI](../../reference/cli.md).

## Details

[ADR-0021](../../adr/0021-dispatch-order-wip-limit-and-expedite.md) and the specs [dispatch-order](../../../openspec/specs/dispatch-order/spec.md) and [dispatch-queue](../../../openspec/specs/dispatch-queue/spec.md).
