# Candidates

Features: `candidate-ranking`

## What it does

Spec candidates are tickets labeled `openspec-candidate`. A ranking role orders them by value and effort, so the pipeline takes the best one first. Findings agents file out of scope become backlog tickets.

## When it acts

When you run `orch candidates`, and in a pipeline step that takes the next candidate. The ranker runs on demand; it never changes a ticket on its own.

## What you see

- `orch candidates` lists candidates with a rank and a reason, and keeps the ranking in batches.
- `orch backlog --from <id>` files a low-priority ticket linked to the one you work on; the same finding is filed once.
- `orch doctor` hints at the feature while `[candidates]` and `[roles.rank]` are missing.

## What you can decide

- `[candidates]` holds the ranking settings, such as the role to use.
- `[roles.rank]` defines the ranker role (kind `rank`); the bundled prompt is `ranker.md`.
- Keys: [Configuration](../../reference/configuration.md). Commands `candidates` and `backlog`: [CLI](../../reference/cli.md).

## Details

[ADR-0025](../../adr/0025-candidate-ranking.md) (ranking and autonomy levels) and the spec [candidate-ranking](../../../openspec/specs/candidate-ranking/spec.md).
