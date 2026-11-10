# Run journal
Features: `run-journal`

## What it does

orch appends one JSON line per agent run and per gate to `runs.jsonl`: ticket, role, tool, model, duration, outcome and usage. The file is append-only, and the reader skips lines it cannot parse.

## When it acts

After every agent run and every gate, while the loop runs. A failed write is logged and never stops the loop.

## What you see

- A subscriber of the event bus writes the pipeline and release-pipeline lines for each run step result; the line types are unchanged.
- One line with stage `debt` per debt filing, with `repo`, `detector`, `group`, `ticket`, `outcome` (`filed` or `reused`), `measured`, `target` and `start`; `orch metrics --debt` counts them. See [Debt](debt.md).
- `orch logs` shows recent runs and their output.
- `orch metrics` sums the journal per change, ticket, role, tool and day, including usage and cost where the tool reports them.
- A `flow-drift` line for each refused transition of the flow engine; `orch flow drift` groups them, see [Flow engine](flow-engine.md).
- `runs.jsonl` in the workspace state directory, readable with any JSON tool.

## What you can decide

- `general.journal` turns recording on or off; see [Configuration](../../reference/configuration.md).
- Filters and output forms of `orch logs` and `orch metrics` are in [CLI](../../reference/cli.md).

## Details

[ADR-0022](../../adr/0022-run-journal-and-usage.md) (journal and usage), the [run-journal spec](../../../openspec/specs/run-journal/spec.md) and the [run-metrics spec](../../../openspec/specs/run-metrics/spec.md).
