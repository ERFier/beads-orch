# Decision records

Features: `decision-records`

## What it does

A decision is a Beads record of type `decision`. orch registers it with a hash of its text, so only a registered, unchanged record counts. Agents read the active records instead of a long decisions file.

## When it acts

At the merge of a ticket that reports a decision, and when you run `orch decisions`. Nothing else writes the registry.

## What you see

- A record per decision, with date, scope and optional ADR number.
- `orch decisions` lists records and imports an existing log or ADR folder; it also accepts and retires records.
- A record whose text changed after registration stops counting until you accept it again.

## What you can decide

- `repos.<db>.adr_dir` is the folder of ADR files to import from.
- `repos.<db>.decisions_file` is the legacy decisions file, kept only as an import source.
- Retire a record with a reason; the record that replaces it is named with `--by`.
- Keys: [Configuration](../../reference/configuration.md). Command `decisions`: [CLI](../../reference/cli.md).

## Details

[ADR-0074](../../adr/0074-decision-records.md), [ADR-0076](../../adr/0076-decisions-retire.md) and the spec [decision-records](../../../openspec/specs/decision-records/spec.md).
