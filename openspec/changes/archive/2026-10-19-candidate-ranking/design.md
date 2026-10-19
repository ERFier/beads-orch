# Design

## Context

- Candidates are Beads tickets labelled only `openspec-candidate` (no `role:`, so never dispatched). Their notes carry user input and links (`related`, `blocks`).
- Agent-only kinds without a worktree exist: plan and replan run in the read-only snapshot; `openspec-archive` tickets are created by orch itself.
- `orch backlog` already exists for agents' out-of-scope findings (label `backlog`); this change must not reuse the name.
- orch state is saved under the state lock; `orch metrics` sums `runs.jsonl`.

## Goals / Non-Goals

**Goals:**
- The ranking the interactive sessions produced by hand, as a repeatable orch run with a stored, comparable result.
- Clear limits on what orch writes to Beads at each autonomy level.

**Non-Goals:**
- Acting on the ranking (proposing, planning, releasing): the change pipeline, `beads-orch-m62`.
- Changing candidate texts or priorities in Beads.

## Decisions

### 1. A `rank` kind run in the snapshot

The ranking ticket is created by orch (like an archive ticket) with `role:<[candidates] role>` (default `rank`), dispatched by the normal loop, and run as an agent in the snapshot root with read-only tools plus the result file. Its prompt context is built by orch: candidate rows (id, title, priority, description, notes), links, candidates closed in the last 7 days with their close reasons, expedited roots, pinned order, and `orch metrics` totals per change (when the journal exists). Text is passed as data under clear headings; the prompt says it is untrusted.

*Alternative:* let the agent query `bd` itself. Rejected: orch controls what the agent sees and the run stays reproducible.

### 2. Result schema and validation

`{"status": "done", "batches": [{"name", "candidates": [...], "size", "blocked_by": [...], "reason"}], "housekeeping": [{"type", "ids": [...], "target"?, "parts"?, "reason"}]}`. orch keeps known fields only, checks ids against open candidates, names against `[a-z0-9-]{1,40}`, sizes against `S|M|L`, types against the four kinds, and caps reasons at 500 characters.

### 3. State and comparison

`state["candidates"] = {"at", "ticket", "batches", "housekeeping", "pinned", "previous"}`. The diff (moved, new, gone) is computed against `previous` and logged.

### 4. Applying actions

- `batch:<name>` labels: remove old `batch:*` labels of the candidate, add the new one.
- `link`: `bd dep add <a> <b> --type related`.
- `close`: `bd close <id>` with the reason and the covering work.
- `merge`: close the duplicate with "duplicate of <target>" and append its notes to the target.
- `split`: create the named parts as new candidates (label `openspec-candidate` only, no role) with the original's notes, then close the original as split.
Every write goes through the existing `bd` wrapper with argument lists; no write ever adds a `role:` label.

### 5. Commands

`orch candidates [--json]`, `orch candidates rank`, `orch candidates accept [all | <n> …]` (numbers from the shown list), `orch candidates pin <batch> …` and `orch candidates pin --clear`.

### 6. Triggers in the loop

At the start of each pass: if `every_h` is set and the last ranking is older, or a change merge happened since the last ranking and `on_change_merged` is true, create the ranking ticket unless one is open.

## Risks / Trade-offs

- [The agent ranks badly] → every rank carries a reason; level 0 is the default; the human pins what matters.
- [Housekeeping closes the wrong candidate] → `close`, `merge` and `split` always need `accept` in this change.
- [Cost of frequent rankings] → triggers are off by default except on request; one open ranking at a time.

## Migration Plan

Nothing to migrate: the table `[candidates]` is optional and level 0 writes nothing to Beads.
