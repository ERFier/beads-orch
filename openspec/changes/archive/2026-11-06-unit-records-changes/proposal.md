# Proposal

## Why

- **Step C2 of the approved rework.** The user approved the architecture rework on 2026-11-05 (ADR-0119). Step C1 (`beads-orch-td2a`, ADR-0124) moved ticket and review state behind `store/tickets.py`. Step C2 does the same for the change-level units: Change, MiniChange, BugBatch, Archive and Resolution. ADR-0119 Decision 5 puts their records behind a repository in `store/`, over today's storage.
- **Code facts (develop, 2026-11-06).** All five units live as untyped dicts in the `specs` section of `state.json`. There are three key forms:
  - `<db>:<folder>` for an OpenSpec or Spec Kit change, written by `specs.plan_change` and `specs.record_plan`;
  - `<db>:bug-batch/<name>` for a bug batch, written by `candidates._apply_bug_batch`;
  - `<db>:replan/<ticket>` for a mini change, written by `gitops.open_replan_change`.
- **No explicit states.** A record stores up to 20 fields. A unit's state is spread over several of them:
  - `done`, `change_merge` (`pending`, `merged`), `blocked` and `slot` hold the lifecycle;
  - `conflict` and `conflict_ticket` (a ticket id, `""` after the fallback to the human, or absent) hold a Resolution;
  - `archive_ticket` and `waiting_for` hold an Archive.

  Each reader puts the state together again on its own, and the readers disagree on details: `slots._records` counts `done` only when it is `True`, `flow.trees` skips any `done` that is not a bool, and the other readers take its truth value.
- **Wide raw access.** Outside `state.py`, 46 sites in 10 modules read or write the section by key: `specs.py` 10, `gitops.py` 10, `candidates.py` 9, `pipeline.py` 5, `slots.py` 3, `graph.py` 3, `flow.py` 2, `loop.py` 2, `cli.py` 1 and `kinds.py` 1. Another 23 functions take a record dict and change it in place, for example `gitops.ensure_integration`, `gitops.sync_integration` and `specs._change_merge`. Tests touch the section in 69 files. Change records have no `version`, unlike ticket entries since C1.

**No saving is claimed.** The change adds no process start, no `bd` call and no git call. Each written record gains two short fields. The Workflow follow-up measures how much `state.json` grows.

Candidates: beads-orch-xnby

Coverage: beads-orch-xnby full

## What Changes

- **Typed records (REQ-608).** `core/units.py` gets three frozen dataclasses: `ChangeRecord`, `MiniChangeRecord` and `BugBatchRecord`. Each has typed fields for every field the code uses today, and `extra` keeps any other stored field. Two sub-records come with them: `ArchiveRecord` (`archive_ticket`, `waiting_for`) and `ResolutionRecord` (`conflict`, `conflict_ticket`). A stored field of the wrong type is read as its default and logged once. A malformed `done` is read as its truth value.
- **Explicit unit states (REQ-609).** Each record has a `state` derived from its stored fields: `waiting-slot`, `open`, `blocked`, `conflict`, `merge-pending`, `merged` or `done`. Transition methods set exactly the fields that today's code sets. A Resolution is `open`, `resolving` or `handed-back`. An Archive is `waiting` or `filed`.
- **One repository (REQ-610).** `store/changes.py` gets `StateChanges` over the `specs` section, and `ports/units.py` gets its Protocol `ChangeRepository` with `get`, `put` and `changes`. A unit's kind is decided by its key form and its `format`. A write stores `version` one more than the record it replaces and refuses a stale write with `StaleRecord`. `save_state` keeps its field merge: `version` by advances (C1), `tickets` as an id union, and `integration_branch` write-once.
- **Compatible storage (REQ-611).** The section keeps its key forms and fields. A written record gains only `version` and `schema`. No `state` field is stored. A record without these fields reads as version 1, schema 1. An older orch keeps the two fields as unknown fields.
- **Branch guards read records (REQ-612).** `gitops.movable` and the `allowed` check of the base merge into an integration branch read the current record through the repository. An integration branch stays movable only while its record is not `done`.
- **The old path is removed (REQ-613).** No module outside `state.py` and `store/changes.py` reads or writes the `specs` section by key. No function takes a change record dict any more. The AST boundary test of C1 is extended to this section.
- **Docs.** ADR-0131, `docs/architecture.md` (module map, state table), `docs/architecture-target.md` (C2 done) and a `changed` fragment.

New:
- state: the fields `version` and `schema` of every written entry of the `specs` section of `state.json`;
- core: `ChangeRecord`, `MiniChangeRecord`, `BugBatchRecord`, `ArchiveRecord`, `ResolutionRecord`, and the states `ChangeState`, `ResolutionState` and `ArchiveState`;
- port: `ChangeRepository` (`ports/units.py`); store: `StateChanges` (`store/changes.py`);
- log line: the existing `state: <key> <field> malformed (<type>); read as default` (ADR-0124), now also for change records.

No new `orch.toml` key, CLI command, hook event, Beads label, metadata key, result-file field or dependency. No user-visible mechanism is added or changed, so no guide page or feature registration changes (proposer rule 7).

Out of scope:
- Pipeline runs, release runs, rankings and proposals (C3, `beads-orch-yb73`). The `pipeline`, `release_pipeline`, `candidates`, `pipeline_requests` and `release_requests` sections stay as they are, `in_flight` included.
- Checked transitions and a stored `state`: the flow engine (F3, `beads-orch-j1ot`) drives the change-level units and may refuse transitions. Until then no transition that today's code makes is refused (design Decision 3).
- The event version: the outbox keeps its version rule for the same reason as in C1 (ADR-0124 Decision 6). The change merge moves to the merge service in B2 (`beads-orch-ox4y`).
- The ticket fields `replans` and `questions_at_replan`, and the refs `refs/orch/replanned/...`. They belong to the ticket record (C1) and to git. "Replan records" here means the mini-change records `<db>:replan/<ticket>`.
- Typed views of `test_budget` and of a change's `tasks` texts. They stay read-only mappings.
- New storage backends (`beads-orch-8qeq`, `beads-orch-iefq`, `beads-orch-7y42`).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `unit-records` (new requirements, none of C1's changed):
  - Change-level records are typed (REQ-608).
  - Change-level units have explicit states (REQ-609).
  - One repository reads and writes change-level records (REQ-610).
  - Change records keep today's storage (REQ-611).
  - Integration branch guards read the current record (REQ-612).
  - No module reads or writes change state by key (REQ-613).

`change-integration`, `integration-conflicts`, `change-slots` and `spec-planning` keep their requirements. Their behaviour is unchanged and now goes through the records.

## Impact

- **Code:**
  - `core/units.py`: the five record types and three state enums.
  - `ports/units.py`: the Protocol `ChangeRepository`.
  - `store/changes.py` (new): `StateChanges`. `store/_fields.py` (new): the typed field reader, moved out of `store/tickets.py` so that both stores share it.
  - Callers move to the repository:
    - `specs.py`: plan, record, sync, finish and archive;
    - `gitops.py`: `change_of`, `replan_record_of`, `held_change`, `resolution_of`, `change_epic`, `ensure_integration`, `sync_integration`, `check_changes`, `movable`, the change merge, the mini change, `merge_priority` and `_test_budget`;
    - `slots.py`, `candidates.py`, `pipeline.py`, `flow.py`, `graph.py`, `cli.py`, `loop.py` and `kinds.py`.
  - The lookups return a record instead of a `(key, dict)` pair.
- **Tests:**
  - `tests/unit`: the record types and states, `StateChanges` on an in-memory state, the `version` merge of `specs` entries, and the extended boundary test.
  - Fixtures that seed `s["specs"]` in today's layout stay as they are, because that layout is the compatibility contract. Tests that call a lookup whose return type changes move to the record and still check the same thing.
  - No new e2e test: no loop behaviour changes. The existing change-integration, mini-change and plan-coverage e2e tests pass.
- **Invariants:** no push, tag or new branch move is added. The base merge into an integration branch and the change merge keep their move paths. Their guards read the current record instead of a dict held by the caller. Hooks are untouched. No record field becomes code or arguments (design "Invariants").
