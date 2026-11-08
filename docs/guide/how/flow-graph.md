# Flow and graph
Features: `flow-graph`

## What it does

`orch flow show` prints orch's built-in flow of tickets, changes and pipeline steps. `orch graph` adds the live work: each ticket, change and review as an instance, with the relations between them. Both read only; they change nothing.

## When it acts

Only when you run one of the two commands. The loop never calls them.

## What you see

- A diagram or a table per level (`pipeline`, `change`, `ticket`): nodes, edges, the conditions on each edge and the bounds that limit a loop.
- A ready-to-merge ticket stands at `human-approval`, `merge` or `approval`, by the same decision `orch status` and `orch pending` show.
- With `--format json`, the `orch-flow` document that tools such as orch-ui read.
- Bounds show the configured value next to the default, for example `general.max_attempts`.

## What you can decide

- Choose a repo, a level and an output format with the options of `orch flow show` and `orch graph`, listed in [CLI](../../reference/cli.md).
- The bounds follow your settings in [Configuration](../../reference/configuration.md).
- The JSON contract is in [Flow graph](../../reference/flow-graph.md).
- `orch flow drift` reports where this definition and the code differ; see [Flow shadow](flow-engine.md).

## Details

[ADR-0080](../../adr/0080-flow-show.md) (flow show), [ADR-0085](../../adr/0085-orch-graph.md) (graph) and the [orch-graph spec](../../../openspec/specs/orch-graph/spec.md).
