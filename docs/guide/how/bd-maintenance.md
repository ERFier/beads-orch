# Beads store maintenance
Features: `bd-maintenance`

## What it does

A Beads database grows with every ticket. When `[repos.<db>.bd_gc] every_h` is set, orch runs `bd gc --skip-decay` at the start of a loop pass once that many hours have passed since the last run. It never deletes issues. Without `bd_gc`, nothing is collected.

## When it acts

At the start of a loop pass, only when the interval has passed. Take `bd backup` before the first collection. Beads' auto-backup (`.beads/backup`) is Beads' own setting, not orch's.

## What you see

- The journal line `bd-gc` for each collection, with its result.
- The journal line `bd-calls`: how many `bd` calls orch made in the past hour.
- The doctor check `bd-store` warns when a store is above 1 GiB and `bd_gc` is not set.

## What you can decide

- Set `every_h` under `[repos.<db>.bd_gc]` to enable collection; leave it out to keep it off.
- Collect by hand: stop orch, then run `bd gc --skip-decay` in the repo.
- Keys are in [Configuration](../../reference/configuration.md).

## Details

[ADR-0115](../../adr/0115-bd-maintenance.md), the [bd-maintenance spec](../../../openspec/changes/bd-maintenance/specs/bd-maintenance/spec.md) and the keys in the [configuration reference](../../reference/configuration.md).
