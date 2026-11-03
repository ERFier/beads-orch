# Model tiers

Features: `model-tiers`

## What it does

A role asks for a model tier (`small`, `standard` or `frontier`) instead of a named tool. Orch derives the tools whose tier fits, so a new model needs one tool entry and no role change.

## When it acts

When orch resolves the tools of a role, before it starts an agent. Roles without a tier use their listed tools as before.

## What you see

- The run journal and `orch status` show which tool a tier resolved to.
- `orch doctor` checks the tools a tier role resolves to.

## What you can decide

- `roles.*.tier` sets the tier a role needs.
- `tools.*.tier` and `tools.*.capabilities` say what a tool offers.
- Keys are in [Configuration](../../reference/configuration.md); the `doctor` command is in [CLI](../../reference/cli.md).

## Details

[ADR-0088](../../adr/0088-model-tiers.md) and the spec [model-tiers](../../../openspec/specs/model-tiers/spec.md).
