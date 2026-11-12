# Boundary debt
Features: `boundary-debt`

## What it does

Planned: keeps the layer boundaries of a repo from eroding unnoticed. The repo owns a boundary budget file; the detector will compare the violations of the layer import rules with it. It is off unless `boundary_budget` is set, and it will be a detector of the [debt framework](debt.md). The detector is not implemented yet; setting the keys only configures them.

## When it acts

Only the two config keys exist so far; the detector itself follows in a later change. With `boundary_budget` unset nothing happens.

## What you see

- A wrong `boundary_budget` or `boundary_debt_target` fails the config load and names the repo and the key.
- Nothing else changes in the loop yet.

## What you can decide

- `boundary_budget`: a repo-relative path of the budget file, without `..`; unset turns the check off.
- `boundary_debt_target`: an integer of 0 or more (default 0).
- All keys: [Configuration](../../reference/configuration.md).

## Details

[ADR-0170](../../adr/0170-boundary-debt.md) and the spec `boundary-debt` in `openspec/changes/debt-boundary-detector`.
