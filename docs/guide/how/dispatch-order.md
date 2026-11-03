# Dispatch order

Features: `expedite`

## What it does

Orch picks the next ticket by priority and keeps the review and merge work in progress under a limit. `orch expedite` moves a ticket, a ticket tree or an OpenSpec change to the front.

## When it acts

At every pass of `orch run`, when it chooses what to start. An expedited ticket stays first until it is done or you remove the mark.

## What you see

- `orch queue` lists the tickets in the order orch starts them.
- `orch status` shows expedited work and the work in progress against the limit.

## What you can decide

- `general.wip_limit` caps the work waiting for review and merge; a new start waits while the limit is reached.
- `orch expedite <id>` puts work first; `orch unexpedite <id>` takes the mark away.
- The key is in [Configuration](../../reference/configuration.md), the commands `expedite`, `unexpedite` and `queue` in [CLI](../../reference/cli.md).

## Details

[ADR-0021](../../adr/0021-dispatch-order-wip-limit-and-expedite.md) and the specs [dispatch-order](../../../openspec/specs/dispatch-order/spec.md) and [dispatch-queue](../../../openspec/specs/dispatch-queue/spec.md).
