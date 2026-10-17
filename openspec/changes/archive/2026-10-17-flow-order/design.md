# Design

## Context

- `loop.run` reads `bd ready` once per pass (`read_ready`), merges ready-to-merge tickets (`_merge_pending_ready`), then calls `next_ticket`, which walks the ready rows per database in `bd ready` order and returns the first one that passes the filters: status `open`, no hold label, a configured role at the repo's level, an available tool, no open sub-tickets, no change hold.
- orch state already holds what the stages need: `tickets[<db>:<tid>]` with `attempts`, `review_rounds`, `sendbacks` and `branch` (set when a worktree is first created); `reviews[<db>:<review>] = <tid>`; `specs[<key>]` with `epic` and `tickets` for a planned change. `config.root_of` finds a ticket's top parent.
- Review tickets inherit the implementation ticket's priority (`kinds.py`), so priority alone cannot put them first.

## Goals / Non-Goals

**Goals:**
- One ordering function that sorts the dispatchable rows of a pass by (expedited rank, stage, `bd ready` position) and is unit-testable without processes.
- No extra `bd` calls per pass beyond the `open_issues` read `next_ticket` already does lazily.

**Non-Goals:**
- Changing ticket priorities in Beads, or making expedite pause other work.
- Ordering across repos by stage. Repos are still walked in `all_dbs()` order; the stage order applies inside each repo's ready list. A cross-repo order would need one merged list and is left to parallel dispatch (`beads-orch-dxl`).
- Logging the start of a gate (`beads-orch-b9z`, first part).

## Decisions

### 1. Filter first, then order

`next_ticket` keeps its filters unchanged and collects every dispatchable row of a database instead of returning the first. A pure function `order(rows, s, open_rows, expedited, wip) -> list` returns them sorted by `(expedite_rank, stage, index_in_ready)`; `next_ticket` returns the first. The existing log-once memos (`_HELD`, `_CHANGE_HELD`, `_WAITING`) stay where they are.

*Alternative:* sort the raw `bd ready` rows before filtering. Rejected: stage needs the role kind and holds, which the filters already resolve.

### 2. Stage from state, not from labels

- Stage 1: the role's `kind` is `review`.
- Stage 2: the ticket's state entry has `attempts`, `review_rounds` or `sendbacks` greater than 0.
- Stage 3: the ticket's tree (`root_of`, or the change record whose `tickets`/`epic` contains it) has another open ticket whose state entry has a `branch`, i.e. it has started and is not closed.
- Stage 4: everything else.

*Alternative:* a `stage:` label. Rejected: labels are writable by agents and would drift from orch's own record.

### 3. WIP count from the ready pass

The number of tickets waiting for review or merge is counted from `open_issues` of every database with `awaiting-review` or `ready-to-merge`, read once per pass when stage-4 rows exist and `wip_limit > 0`. If it exceeds `wip_limit`, stage-4 rows are dropped from the ordered list (expedited ones excepted). A log line is written when the waiting set changes, keyed like `_WAITING`.

### 4. Expedite in state

`state["expedited"]` is a list of `{"db", "kind": "ticket"|"change", "id", "since"}` in marking order. A row's `expedite_rank` is the index of the first root whose tree contains it (descendant of the ticket via parent, or member of the change record's `tickets`, or below its `epic`); rows outside any tree get `len(expedited)`. Marks whose root is closed or whose change record is `done` are removed at the start of a pass with one log line. `orch expedite` validates the target with `bd show` / the change folder and writes state under the existing state lock (ADR on concurrent commands); it never writes to Beads.

*Alternative:* raise priorities in Beads (what the user did by hand). Rejected: later tickets and the planner's priorities undo it, and it destroys the original priorities.

### 5. Status from the same functions

`cmd_status` reuses the stage function and the WIP count, so the summary matches what `orch run` would pick. Review pairs come from `state["reviews"]`; question waits from the stored questions with `blocks`; `awaiting-repo` from `wps`.

### 6. Running marker names the merge

When the review processor starts the merge of its parent, it updates the marker with `"step": "merge"` and `"merging": "<tid>"`; the merge clears both again. Recovery at startup keeps using only `db` and `tid`.

### 7. Config key

`[general] wip_limit`: non-negative integer, default 2, validated at load like the other integer keys (bool excluded). Documented in `docs/extending.md` and the `orch init` templates.

## Risks / Trade-offs

- [Stage 3 makes a big in-flight change starve a new one] → that is the intent (finish before starting); expedite overrides it, and the WIP limit only holds stage 4.
- [WIP limit stalls the loop when reviews cannot run, e.g. the review provider is paused] → stage-4 work waits only while reviews are pending; the hold is logged and visible in `orch status`; `wip_limit = 0` turns it off.
- [Per-repo ordering is not global] → documented as a non-goal; single-repo workspaces, the common case, are fully ordered.
- [More state reads per pass] → the stage function reads in-memory state; the only new `bd` read is one `open_issues` per database when stage-4 rows exist.

## Migration Plan

- No migration: `wip_limit` and `expedited` are optional; older `orch.toml` and `state.json` files load unchanged.
- Behaviour change for running workspaces: new work waits while more than 2 tickets are in review or merge. The changelog names it and how to switch it off (`wip_limit = 0`).
- Rollback: revert the change; `expedited` and the marker fields are ignored by older versions.
