# ADR-0131: Typed, versioned change-level records behind one repository in `store/`

Status: Accepted · Date: 2026-11-06 · Candidate `beads-orch-xnby` · Spec `openspec/changes/unit-records-changes` · Capability `unit-records` (REQ-608 to REQ-613) · Implements [ADR-0119](0119-target-architecture.md) Decision 5 for the Change, MiniChange, BugBatch, Archive and Resolution units · Builds on [ADR-0124](0124-unit-records-tickets.md) (C1: ticket and review records, `StaleRecord`, the `version` merge) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0161](0161-flow-engine-changes.md) (D3): flow engine checks change-level transitions; records store node.

## Context

This is step C2 of the architecture rework the user approved on 2026-11-05 (ADR-0119). Step C1 (`beads-orch-td2a`, ADR-0124) moved ticket and review state behind `store/tickets.py`. ADR-0119 Decision 5 puts the change-level records behind a repository in `store/` too, over today's storage. C1 added `TicketRecord`, `ReviewRecord`, `StaleRecord`, the Protocol `TicketRepository` and `store/tickets.py`, and gave `state._merge_fields` a `version` rule that already applies to both field-merged sections, `specs` and `tickets` (`_FIELD_MERGED_SECTIONS`).

Facts on `develop`, 2026-11-06:

- **Three key forms.** All five units live as untyped dicts in the `specs` section of `state.json`:
  - `<db>:<folder>` for an OpenSpec or Spec Kit change, written by `specs.plan_change` and `specs.record_plan`;
  - `<db>:bug-batch/<name>` for a bug batch, written by `candidates._apply_bug_batch`;
  - `<db>:replan/<ticket>` for a mini change, written by `gitops.open_replan_change`.
- **Stored fields.** A record can hold up to 20 fields:

  | Field | Value | Used by |
  |---|---|---|
  | `format` | `openspec`, `speckit`, `bugs` or `replan` | all kinds |
  | `tickets` | member id → task ids (a list of ids in old records) | all kinds |
  | `tasks` | task id → text | change, bug batch (`{}`) |
  | `commit` | base commit of the last plan | change |
  | `epic` | the epic (for a mini change, the replanned ticket) | all kinds |
  | `change_ticket` | the change ticket (ADR-0041) | change |
  | `open_plan` | the open planning ticket | change |
  | `integration` | `True` or absent | all kinds |
  | `integration_branch` | the branch orch created | all kinds |
  | `branch_prefix` | the prefix of the mini change's branch | mini change |
  | `blocked` | why no integration branch could be created | all kinds |
  | `conflict` | paths of a base conflict | all kinds |
  | `conflict_ticket` | the resolution ticket, `""` after the fallback to the human | all kinds |
  | `change_merge` | `pending`, then `merged` | change, bug batch |
  | `done` | `True` | all kinds |
  | `archive_ticket` | the archive ticket | OpenSpec change |
  | `waiting_for` | open tickets below the epic | change, bug batch |
  | `test_budget` | the test-budget measurement | change, bug batch |
  | `slot`, `slot_since` | `waiting` and the time it started | bug batch |

- **No explicit state.** A unit's state is spread over several fields: `done`, `change_merge`, `blocked` and `slot` hold the lifecycle; `conflict` and `conflict_ticket` hold a Resolution; `archive_ticket` and `waiting_for` hold an Archive. Each reader puts the state together on its own, and the readers disagree: `slots._records` counts `done` only when it is `True`, `flow.trees` skips any `done` that is not a bool, the others take its truth value.
- **Wide raw access.** Outside `state.py`, 46 sites in 10 modules read or write the section by key: `specs.py` 10, `gitops.py` 10, `candidates.py` 9, `pipeline.py` 5, `slots.py` 3, `graph.py` 3, `flow.py` 2, `loop.py` 2, `cli.py` 1 and `kinds.py` 1. Another 23 functions take a record dict and change it in place, for example `gitops.ensure_integration`, `gitops.sync_integration` and `specs._change_merge`. Lookups such as `gitops.change_of` and `replan_record_of` return `(key, dict)`. Tests touch the section in 69 files.
- **No version.** Change records have no `version`, unlike ticket entries since C1.
- **Concurrency today.** Each pass and each parallel job works on its own copy of the state, and `save_state` merges it into the disk document field by field: `tickets` as an id union, `integration_branch` never dropped once set (`beads-orch-mf3l`), `version` by advances (ADR-0124 Decision 4).

**No saving is claimed.** The change adds no process start, no `bd` call and no git call. Each written record gains two short fields; the Workflow follow-up of the change measures how much `state.json` grows.

## Decision

### Decision 1: Three record kinds and two sub-records in `core`

`core/units.py` gets a frozen base `_ChangeLevelRecord` with the fields `ref`, `version: int`, `schema: int`, `tickets: Mapping[str, tuple[str, ...]]`, `epic: str | None`, `integration: bool`, `integration_branch: str | None`, `blocked: str | None`, `resolution: ResolutionRecord | None`, `done: bool` and `extra` (a read-only mapping of every other stored field). Three frozen subclasses:

- `ChangeRecord` (kind `change`, key the folder path) adds `format`, `tasks` (read-only mapping), `commit`, `change_ticket`, `open_plan`, `change_merge: Literal["pending", "merged"] | None`, `archive: ArchiveRecord | None` and `test_budget` (read-only mapping or `None`).
- `BugBatchRecord` (kind `bug-batch`, key `bug-batch/<name>`) adds `tasks`, `change_merge`, `slot_waiting_since: str | None` (set exactly when `slot` is `waiting`), `archive` (it uses only `waiting_for`) and `test_budget`.
- `MiniChangeRecord` (kind `mini-change`, key `replan/<ticket>`) adds `branch_prefix: str | None`.

Two frozen sub-records:

- `ArchiveRecord` (kind `archive`, same key as its change): `ticket` (stored `archive_ticket`) and `waiting_for: tuple[str, ...]`.
- `ResolutionRecord` (kind `resolution`, same key): `paths: tuple[str, ...]` (stored `conflict`) and `ticket: str | None` (stored `conflict_ticket`: an id, `""` or absent).

A sub-record has a `ref` and a state (Decision 2) but no version of its own: it is written with its change. Each record has `key` (giving the state key `<db>:<key>` used in log lines), `evolve(**fields)` (the next version; an unknown field raises `TypeError`) and `to_unit() -> UnitRecord` (the derived state; sub-records appear in `data`). `ChangeUnit = ChangeRecord | MiniChangeRecord | BugBatchRecord`. A `tickets` value in the old list form reads as id → `()`, and the next write stores the mapping form, which every reader accepts today.

Rejected:
- One `ChangeRecord` with a `kind` field for all three key forms. Each kind has its own fields (`branch_prefix`, `slot`, `archive_ticket`), and code would check the kind again at every use.
- Archive and Resolution as records in their own state section. An older orch would not find them, and today's crash recovery looks for them in the change record (ADR-0038).

### Decision 2: Explicit states, derived from the stored fields

`ChangeState` (a `StrEnum` in `core/units.py`) has `waiting-slot`, `open`, `blocked`, `conflict`, `merge-pending`, `merged` and `done`. A record's `state` property follows the first rule that matches:

| State | Rule |
|---|---|
| `done` | `done` is set |
| `merged` | `change_merge` is `merged` |
| `conflict` | a resolution exists |
| `blocked` | `blocked` is set |
| `merge-pending` | `change_merge` is `pending` |
| `waiting-slot` | a bug batch with `slot` `waiting` |
| `open` | none of the above |

This is the order in which today's code checks the fields: `check_changes` checks a conflict before `blocked`, and the holds keep a member waiting even while a merge is pending. A mini change is never `merge-pending` or `merged`.

`ResolutionState`: `open` (paths but no ticket, so the human is asked), `resolving` (a ticket id is stored), `handed-back` (the ticket is `""`). A resolution exists while `conflict` is non-empty or `conflict_ticket` is present, the test `check_changes` uses today. `ArchiveState`: `waiting` (`waiting_for` non-empty) and `filed` (`archive_ticket` set).

**No `state` field is stored.** The transitions are named methods; each returns the next version and sets exactly the stored fields today's code sets at that point:

- `blocked_by(reason)`, `unblocked()`;
- `in_conflict(paths)`, `resolving(ticket)`, `handed_back()`, `conflict_cleared()`;
- `merge_pending()`, `merged()`, `finished()`;
- `slot_granted()` (removes `slot` and `slot_since`);
- `archive_filed(ticket)`, `waiting_for(ids)`, `waiting_cleared()`;
- `reopened(...)`, the revised plan of `record_plan`: it drops `done` and, for a new plan, the stale `integration_branch`, `conflict`, `blocked` and `change_merge`.

Rejected:
- Storing a `state` field. It would duplicate the fields an older orch reads and writes, and the two could disagree after a downgrade.
- Deriving the state at each call site, as today. That is the duplication this change removes.

### Decision 3: No transition is refused yet

A transition method does not check the state it starts from. Today's code reaches some combinations in recovery paths, for example `merged()` after a crash between the merge and the save; refusing them would change behaviour. Transitions are not checked until the flow engine (F3, `beads-orch-j1ot`) drives the change-level units with the state machines of `flowdef`.

Rejected: checked transitions now. Each refused transition would need a recovery rule, and F3 owns those rules.

*Amendment 2026-11-09:* [ADR-0161](0161-flow-engine-changes.md) (F3): change-level transitions are now checked by the flow engine. Each Change, BugBatch, MiniChange and Archive record stores `node`, `to_unit()` returns it as the state, and the derived state stays as the condition (MODIFIED REQ-609, REQ-611). A refused transition holds the change's epic.

### Decision 4: One repository with `get`, `put` and `changes`

```python
# ports/units.py
class ChangeRepository(Protocol):
    def get(self, db: str, key: str) -> ChangeUnit | None: ...  # reads without creating
    def put(self, record: ChangeUnit) -> ChangeUnit: ...  # raises StaleRecord
    def changes(self, db: str | None = None) -> Iterator[ChangeUnit]: ...  # key order
```

`store/changes.py` (new) implements it as `StateChanges(s)`, a thin view over the pass's state dict, built by `store.changes.changes(s)`.

- `get` returns `None` when there is no entry or the entry is not a dict, and creates nothing.
- `put` writes the whole entry: the typed fields in their stored form, `extra`, `version` and `schema`. An absent entry needs version 1, a held entry the held version plus one; any other version raises `StaleRecord` and changes nothing. A field that is `None` or empty and was absent stays absent, and a held field written back unchanged keeps its stored form, so an entry differs from the disk copy only in the fields the pass changed and in `version`. This keeps `integration_branch` and the `tickets` union mergeable.
- `changes` yields the records in key order and skips entries that are not dicts.

The kind follows the key form and `format`, as `slots._records` and `finish_closed_replans` decide it today: a `replan/<ticket>` key with format `replan` is a mini change, a `bug-batch/<name>` key with format `bugs` is a bug batch, every other entry is a change with its stored `format`.

The lookups stay in their modules and become queries over `changes()`: `gitops.change_of`, `replan_record_of`, `held_change`, `resolution_of` and `change_epic` return a record or `None` instead of `(key, dict)`. The module-level imports of `store/changes.py` are only `core`, `ports`, `config` and `util`, as for `store/tickets.py`; `flow.py` imports `store.changes` the way it imports `store.tickets`.

Rejected:
- Putting the lookups into the repository. `held_change` needs legacy question files and the ticket repository; a store method that reads question files would wrap half of `gitops`.
- A write per field. It keeps field names as strings and gives no point at which a version is checked.

### Decision 5: Callers write through the repository, not into the dict

The 23 functions that take a record dict take a record instead. A function that changes a record writes the next version with `put` and returns it to its caller. Where today's code changes the record and then calls another function that reads it (for example `_change_merge` setting `pending` before `merge_or_hold`), the caller `put`s first, so the second function reads the new version through the repository. The order of writes and of `save_state` calls stays the same.

Rejected: a mutable dict wrapper. Writes would not go through `put`, so no version could be checked (C1's reason for the same choice).

### Decision 6: Malformed fields keep today's reading where safety depends on it

The typed field reader of `store/tickets.py` moves into `store/_fields.py` (new), shared by both stores. A value of the wrong type reads as the field's default and logs `state: <key> <field> malformed (<type>); read as default` once per key and field per process. Unknown fields go to `extra` and are written back unchanged. Two fields keep today's reading:

- `done`: a non-bool value reads as its truth value and is logged. A done record moves no branch and starts no ticket, so this is the safe side.
- `integration`: reads as `True` only when it is `True`, as every reader checks today.

A malformed `integration_branch` reads as `None`; `movable` then refuses its branch.

Rejected:
- Raising on a malformed field. A bad local file would stop the loop.
- The default `False` for a malformed `done`. It would reopen a finished change and make its branch movable again.

### Decision 7: Removing the old path

No module other than `state.py` and `store/changes.py` reads or writes the `specs` section by key, and no function takes a change record dict. `state.py` keeps the section in `_DICT_SECTIONS` and `_FIELD_MERGED_SECTIONS`.

`tests/unit/test_ticket_store_boundary.py` is extended, not copied. Its AST check runs once per section group: the C1 group (`tickets`, `reviews`, `pending_reviews`, `index`) exempts `state.py`, `shared.py` and `store/tickets.py`; the new group (`specs`) exempts `state.py` and `store/changes.py`. The state receivers are those of C1 (the attribute `.s` already covers `ctx.s`). Not flagged, because they do not touch the section: `"specs"` as a folder name in `openspec.py`, `approval.TEST_DIRS` and `cli._SPEC_GLOB_DIR`.

Test fixtures that seed or read `s["specs"]` in the stored layout stay as they are: that layout is the compatibility contract (REQ-611), and these tests now also show that the store reads it.

Rejected: rewriting every fixture through the repository. It would hide whether today's stored layout is still read and touch 69 files for no added check.

## Requirements

| Id | Requirement | Capability |
|----|-------------|------------|
| REQ-608 | Change-level records are typed | unit-records |
| REQ-609 | Change-level units have explicit states | unit-records |
| REQ-610 | One repository reads and writes change-level records | unit-records |
| REQ-611 | Change records keep today's storage | unit-records |
| REQ-612 | Integration branch guards read the current record | unit-records |
| REQ-613 | No module reads or writes change state by key | unit-records |

## Invariants

- **No push; branch moves only through `merge_into` and the existing move paths:** no move is added.
  - `gitops.movable` reads the records through the repository. A target is movable only when it is the base branch or the `integration_branch` of a record that is not `done`.
  - The `allowed` callback of the base merge in `sync_integration` used to read the caller's dict. It now reads the current record with `get` under the branch lock, so the check sees the latest write of this pass.
  - The change merge keeps its path through `merge_into`.
- **A plugin hook never stops the loop:** untouched. `StaleRecord` is a programming error raised in tests, never caught to hide a write.
- **Agent output is untrusted:** no record field becomes code or arguments. A branch name in a record is still checked with `git check-ref-format` before orch creates the branch. Member ids of a mini change still come from one `bd list`, never from a result file.
- **Compatibility:** `orch.toml`, the result file and the Beads orch record are unchanged. The `specs` section keeps its key forms and fields and gains `version` and `schema` per written entry. An older orch keeps them as unknown fields.
- **No runtime dependency** (ADR-0004): `core`, `ports` and `store` use the standard library only.

## Rejected alternatives

Each decision lists its own. In short: one record type with a `kind` field, Archive and Resolution in their own section, a stored `state` field, per-call-site state derivation, checked transitions before F3, lookups inside the repository, per-field writes, a mutable dict wrapper, raising on malformed fields, `False` for a malformed `done`, and rewriting every fixture through the repository.

## Consequences and risks

- **Wide caller churn in `gitops.py` and `specs.py`.** The tasks go module by module, `gitops` first because its signatures change. Each keeps its modules' existing tests passing; the boundary test comes last.
- **A caller that read a dict after another function changed it.** Decision 5: write with `put` first and read through the repository. A stale held record raises `StaleRecord` in the tests instead of losing the write.
- **Truth-value `done` differs from `slots`' `is True` for hand-edited values.** Only a non-bool `done` is affected, and it is logged. Today the readers disagree on such values; afterwards they all read it the same way.
- **`state.json` grows** by two short fields per written record. The Workflow follow-up measures it.
- **Import cycles:** `store/changes.py` imports only `core`, `ports`, `config` and `util` at module level.
- **Two version notions for a while.** As in C1 (ADR-0124 Decision 6), event keys keep the outbox's own numbering; the change merge moves to the merge service in B2 (`beads-orch-ox4y`).
- **Security:** no new risk. The records hold only data orch already stores, and the branch guards keep their rules. The security index lines for REQ-608 to REQ-613 are owned by the security-architect ticket of this change.

## Implementation guidance

Order (one ticket each, from `openspec/changes/unit-records-changes/tasks.md`):

1. Record types and state enums in `core/units.py` (Decisions 1, 2, 3); tests in `tests/unit/test_core_vocabulary.py`.
2. `store/_fields.py` (moved reader), `ports/units.py` (`ChangeRepository`), `store/changes.py` (Decisions 4, 6); tests in a new `tests/unit/test_change_store.py` and the `version` merge of `specs` entries in `tests/unit/test_state.py`.
3. Move the callers (Decision 5): `gitops.py` first (lookups, `ensure_integration`, `sync_integration`, `check_changes`, `movable`, the change merge, the mini change, `merge_priority`, `_test_budget`) together with the callers of its changed signatures in `specs.py`, `loop.py` and `kinds.py`; then the rest of `specs.py`; then `slots.py`/`candidates.py`/`pipeline.py`; then the readers `flow.py`/`graph.py`/`cli.py`/`loop.py`. Each keeps every assertion of its tests; the branch-guard tests (REQ-612) are marked security-sensitive.
4. Extend `tests/unit/test_ticket_store_boundary.py` with the `specs` group (Decision 7).
5. Docs: `docs/architecture.md` (module map, state table), `docs/architecture-target.md` (C2 done), fragment `changelog.d/+beads-orch-xnby.changed.md`.

Error paths: a stale `put` raises `StaleRecord` and changes nothing; a malformed field or a non-dict entry reads as the default (a non-dict entry is skipped by `changes` and gives `None` from `get`) and logs once per key and field per process; an unknown `evolve` field raises `TypeError`.

## Migration

No `orch.toml` change and no action for workspaces. The first write of each record adds `version` and `schema` (1) and stores a list-form `tickets` as a mapping. A record without them reads as version 1, schema 1. Rollback: an older orch reads the records as today and keeps the two fields as unknown fields.

Out of scope: run-level records (C3, `beads-orch-yb73`: the `pipeline`, `release_pipeline`, `candidates`, `pipeline_requests` and `release_requests` sections, `in_flight` included); checked transitions and a stored `state` (F3, `beads-orch-j1ot`); the event version (ADR-0124 Decision 6, B2 `beads-orch-ox4y`); the ticket fields `replans` and `questions_at_replan` and the refs `refs/orch/replanned/...`; typed views of `test_budget` and of a change's `tasks` texts, which stay read-only mappings; new storage backends (`beads-orch-8qeq`, `beads-orch-iefq`, `beads-orch-7y42`).
