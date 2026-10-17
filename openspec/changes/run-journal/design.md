# Design

## Context

- `agents.run_agent` creates a session id per run (strategies with `sessions = True` pass `--session-id`), writes `.orchestra/logs/<db>__<tid>__<tool>__<epoch>[__rerun].log` at the end, and returns `meta` with the failure class, tool and session.
- `gitops.run_gate` decides reuse, then `_execute_gate` runs the gate command and the optional rerun; the caller logs the outcome. No start line, no duration.
- State is saved under a state lock (ADR on concurrent commands); `.orchestra/` holds state, questions, decisions and logs.
- `scripts/orch_stats.py` (developer script, not installed) parses Claude transcripts (`cost-state` rows, message `usage`) and Codex sessions (`token_count` events), matched to runs by start time.

## Goals / Non-Goals

**Goals:**
- One append-only file that later features (status, ETA, UI, change pipeline) can read without parsing logs.
- Usage from the tools' own records, with no change to how tools are invoked.

**Non-Goals:**
- Streaming agent output into the log while the run lasts (a later option per tool).
- Copying transcripts; the journal stores their path only.
- Budgets or cost limits that stop work.

## Decisions

### 1. JSON Lines in the data directory

`.orchestra/runs.jsonl`, one object per line with `"v": 1` and `"type": "agent" | "gate"`. Append with `O_APPEND` under the state lock, one `write` per line. Readers skip lines that do not parse or lack `v`/`type`.

*Alternative:* store runs in `state.json`. Rejected: it grows without bound and is rewritten on every save. *Alternative:* SQLite. Rejected: more than an append-only log needs, and the stdlib-only rule allows it but tools around it (grep, the stats script) prefer text.

### 2. Transcript path from the strategy

A strategy may implement `transcript(session, cwd) -> Path | None`. Claude Code: `~/.claude/projects/<cwd with every non-alphanumeric character replaced by '-'>/<session>.jsonl`, returned only if it exists. Codex: the newest file under `~/.codex/sessions/` whose first record's start is within the run's window, else None. The path is recorded, never opened for writing.

### 3. Usage readers as strategy methods

`usage(transcript: Path, start, end) -> dict | None` with the field names of the spec. Size limit 50 MB per file, line limit 1 MB, numbers must be int/float ≥ 0, model names truncated to 100 characters. Claude: the last `cost-state` row's `modelUsage` and `totalCostUSD`, else the sum of per-message `usage` deduplicated by message id (the stats script's logic, moved into the package). Codex: the last `token_count` total and the `turn_context` model; no cost.

### 4. Gate lines and journal in one place

`run_gate` logs `<tid>: <stage> gate started` before `_execute_gate`, measures with `time.monotonic()`, and passes start/end/outcome to the journal. `_execute_gate` reports the rerun separately so the journal can hold both lines. The existing result lines get ` in <n> s`.

### 5. Commands

`orch logs` and `orch metrics` read only the journal and the log files it names; no `bd` call except to map a ticket to its parent for the per-change table (one `bd show` per distinct ticket, cached per command).

### 6. The stats script

`scripts/orch_stats.py` prefers journal lines for runs they cover and keeps its reconstruction for older runs, so the statistics history stays comparable.

## Risks / Trade-offs

- [Transcript format changes in a tool release] → readers ignore unknown shapes and record no usage; `orch metrics` shows the share of runs with usage, so a drop is visible.
- [Journal grows] → about 400 bytes per line, some thousand lines per week; no rotation in this change, documented.
- [Clock changes or machine sleep inflate durations] → durations come from `time.monotonic()`; start/end are wall times for display only.
- [Paths in the journal reveal home-directory layout] → the journal stays in `.orchestra/`, which is git-ignored, and holds no secrets.

## Migration Plan

- Nothing to migrate: the journal starts with the first run after the upgrade. Older runs stay visible through the stats script's reconstruction.
- Rollback: revert; `runs.jsonl` is ignored by older versions.
