# Dispatch order
Features: `expedite`

## What it does

Orch picks the next ticket by priority and keeps the review and merge work in progress under a limit. `orch expedite` moves a ticket, a ticket tree or an OpenSpec change to the front.

## When it acts

At every pass of `orch run`, when it chooses what to start. The ranking ticket (role kind `rank`) is never held by the WIP limit and never counted by it. An expedited ticket stays first until it is done or you remove the mark.

## What you see

- `orch queue` lists the tickets in the order orch starts them.
- `orch status` shows expedited work and the work in progress against the limit, for example `in review or merge 3, new running 1, limit 2: new work held`. With expedited work it adds `expedite reorders only; other work still starts`.
- A ranking ticket starts even while `new work held` shows; it is not new work for the limit.
- `orch queue --all` gives the reason, for example `1 in review or merge, 1 new running, wip_limit 2`.

## What you can decide

- `general.wip_limit` caps the work waiting for review and merge; tickets in review or merge plus running new work must stay below it, or new work waits. Raise it to start more; `0` turns it off.
- `wip_limit` does not apply to ranking tickets.
- `orch expedite <id>` puts work first (an expedited, unranked candidate also requests a ranking); `orch unexpedite <id>` takes the mark away.
- The key is in [Configuration](../../reference/configuration.md), the commands `expedite`, `unexpedite` and `queue` in [CLI](../../reference/cli.md).

## Details

[ADR-0021](../../adr/0021-dispatch-order-wip-limit-and-expedite.md) and the specs [dispatch-order](../../../openspec/specs/dispatch-order/spec.md) and [dispatch-queue](../../../openspec/specs/dispatch-queue/spec.md).
