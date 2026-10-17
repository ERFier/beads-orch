# run-metrics Specification

## Purpose
Defines how orch captures token usage and cost of each agent run from the tool's own records, and how it reports runs, time and cost from the run journal.

## Requirements

### Requirement: Usage is read from the tool's records
After a run, a strategy that can read usage SHALL add to the run's journal line the input tokens, cached input tokens, cache-write tokens, output tokens, model names and cost in USD when the tool reports it. The Claude Code and Codex strategies SHALL provide such a reader; other strategies SHALL record no usage. The records SHALL be parsed as untrusted data: only known fields, numbers checked to be non-negative, a size limit per file, and no field used as a command, path to write, or argument.

#### Scenario: Claude Code run
- **WHEN** a Claude Code run with session id `s` ends and its transcript reports usage and a total cost
- **THEN** the run's journal line has the token counts, the model and the cost

#### Scenario: Tool without a reader
- **WHEN** a run with the generic strategy ends
- **THEN** its journal line has no usage fields, and the run is still journaled

#### Scenario: Malformed transcript
- **WHEN** the transcript has invalid JSON lines, negative numbers or is larger than the size limit
- **THEN** the bad parts are ignored, the run is journaled, and orch does not fail

### Requirement: orch metrics reports the journal
`orch metrics` SHALL sum the journal per change or epic, per ticket, per role, per tool and per day: number of runs, agent time, gate time, tokens, cost, and the share of runs with usage data. `--since <date>` SHALL limit the window, and `--csv <dir>` SHALL write one CSV file per table. Totals SHALL say when some runs have no usage data instead of reporting zero cost.

#### Scenario: Cost per change
- **WHEN** change `x` had 20 runs with usage and 2 without
- **THEN** `orch metrics` shows the cost of `x` and `20/22 runs with usage`

#### Scenario: Window
- **WHEN** the user runs `orch metrics --since 2026-10-17`
- **THEN** only journal lines that started on or after that date are summed

#### Scenario: Empty journal
- **WHEN** no `runs.jsonl` exists
- **THEN** `orch metrics` says there is no journal yet and exits 0
