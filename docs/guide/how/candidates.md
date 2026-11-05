# Candidates
Features: `candidate-ranking`

## What it does

Spec candidates are tickets labeled `openspec-candidate`. A ranking role orders them by value and effort, so the pipeline takes the best one first. Findings agents file out of scope become backlog tickets.

## When it acts

When you run `orch candidates`, and in a pipeline step that takes the next candidate. The ranker runs on demand, after a change merge or when `every_h` has passed, and when you expedite or pin an open candidate that the ranking does not hold yet (once per id, only with a `rank` role). It never changes a ticket on its own.

## What you see

- `orch candidates` lists candidates with a rank and a reason, and keeps the ranking in batches.
- `orch expedite <id>` or `orch candidates pin <id>` on such a candidate prints `<id> is not in the ranking; orch requests a ranking at its next poll`. The ranking ticket is not held by the WIP limit.
- `orch backlog --from <id>` files a low-priority ticket linked to the one you work on; the same finding is filed once.
- `orch doctor` hints at the feature while `[candidates]` and `[roles.rank]` are missing.

## What you can decide

- `[candidates]` holds the ranking settings, such as the role to use.
- `[roles.rank]` defines the ranker role (kind `rank`); the bundled prompts are `ranker.md` (final step), `ranker-bugs.md` (bug step) and `ranker-shortlist.md` (shortlist step, [ADR-0120](../../adr/0120-rank-shortlist.md)).
- Expediting or pinning a new candidate is enough to get it ranked; no `orch candidates rank` is needed.
- Keys: [Configuration](../../reference/configuration.md). Commands `candidates` and `backlog`: [CLI](../../reference/cli.md).

## Details

[ADR-0025](../../adr/0025-candidate-ranking.md) (ranking and autonomy levels) and the spec [candidate-ranking](../../../openspec/specs/candidate-ranking/spec.md).
