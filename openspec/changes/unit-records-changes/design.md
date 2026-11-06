# Design

## Context

ADR-0119 Decision 5 puts the unit records behind repositories in `store/`, over today's storage. C1 (ADR-0124) did this for tickets and reviews. It added `TicketRecord`, `ReviewRecord`, `StaleRecord`, the Protocol `TicketRepository` and `store/tickets.py`, and gave `state._merge_fields` a `version` rule. That rule already applies to both field-merged sections, `specs` and `tickets` (`_FIELD_MERGED_SECTIONS`).

The `specs` section of `state.json` maps `<db>:<key>` to a record dict. A record can hold these fields:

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

Each pass and each parallel job works on its own copy of the state, and `save_state` merges it into the disk document field by field. `tickets` merges as an id union, `integration_branch` is never dropped once it is set (`beads-orch-mf3l`), and `version` merges by advances (ADR-0124 Decision 4). Today, callers find a record with lookups such as `gitops.change_of` and `replan_record_of`, which return `(key, dict)`, and then change the dict in place.

## Goals / Non-Goals

**Goals:**
- typed, versioned records for Change, MiniChange and BugBatch, with Archive and Resolution as typed sub-records;
- explicit unit states;
- one repository that every caller uses;
- removal of every raw access to the `specs` section outside the store.

All of this with feature parity and compatible storage.

**Non-Goals:**
- run-level records (C3);
- checked transitions and a stored state (F3);
- the event version;
- new storage backends;
- typed views of `test_budget` and of the task texts.

## Decisions

### Decision 1: Three record kinds and two sub-records in `core`

`core/units.py` gets a frozen base `_ChangeLevelRecord` with these fields:
- `ref`, `version`, `schema`;
- `tickets` (`Mapping[str, tuple[str, ...]]`) and `epic`;
- `integration` (`bool`) and `integration_branch`;
- `blocked` (`str | None`) and `resolution` (`ResolutionRecord | None`);
- `done` (`bool`) and `extra`.

There are three subclasses:
- `ChangeRecord` (kind `change`, key the folder path) adds `format`, `tasks`, `commit`, `change_ticket`, `open_plan`, `change_merge` (`"pending"`, `"merged"` or `None`), `archive` (`ArchiveRecord | None`) and `test_budget`.
- `BugBatchRecord` (kind `bug-batch`, key `bug-batch/<name>`) adds `tasks`, `change_merge`, `slot_waiting_since` (`str | None`; it is set exactly when `slot` is `waiting`), `archive` (it uses only `waiting_for`) and `test_budget`.
- `MiniChangeRecord` (kind `mini-change`, key `replan/<ticket>`) adds `branch_prefix`.

There are two sub-records:
- `ArchiveRecord` (kind `archive`, same key as its change) holds `ticket` (`archive_ticket`) and `waiting_for` (`tuple[str, ...]`).
- `ResolutionRecord` (kind `resolution`, same key) holds `paths` (`conflict`) and `ticket` (`conflict_ticket`: an id, `""` or `None`).

A sub-record has a `ref` and a state (Decision 2). It carries no version of its own: it is written with its change.

Each record has:
- `key`, which gives the state key `<db>:<key>` that log lines use today;
- `evolve(**fields)`, which returns the next version and refuses an unknown field;
- `to_unit()`, which gives the `UnitRecord` view with the derived state. Sub-records appear in `data`.

`tickets` in the old list form reads as id → `()`, and the next write stores it as a mapping. Every reader of today accepts the mapping form.

Rejected: one `ChangeRecord` with a `kind` field for all three key forms. Each kind has its own fields (`branch_prefix`, `slot`, `archive_ticket`), and code would check the kind again at every use.

Also rejected: Archive and Resolution as records in their own state section. An older orch would not find them, and today's crash recovery looks for them in the change record (ADR-0038).

### Decision 2: Explicit states, derived from the stored fields

`ChangeState` has the values `waiting-slot`, `open`, `blocked`, `conflict`, `merge-pending`, `merged` and `done`. A record's `state` follows the first rule that matches:

| State | Rule |
|---|---|
| `done` | `done` is set |
| `merged` | `change_merge` is `merged` |
| `conflict` | a resolution exists |
| `blocked` | `blocked` is set |
| `merge-pending` | `change_merge` is `pending` |
| `waiting-slot` | a bug batch with `slot` `waiting` |
| `open` | none of the above |

This order is the order in which today's code checks the fields. `check_changes` checks a conflict before `blocked`, and the holds keep a member waiting even while a merge is pending. A mini change is never `merge-pending` or `merged`.

`ResolutionState` has three values:
- `open`: paths but no ticket, so the human is asked;
- `resolving`: a ticket id is stored;
- `handed-back`: the ticket is `""`.

A resolution exists while `conflict` is non-empty or `conflict_ticket` is present, which is the test `check_changes` uses today.

`ArchiveState` has two values: `waiting` (`waiting_for` is non-empty) and `filed` (`archive_ticket` is set).

The transitions are named methods. Each one returns the next version and sets exactly the stored fields that today's code sets at that point:
- `blocked_by(reason)` and `unblocked()`;
- `in_conflict(paths)`, `resolving(ticket)`, `handed_back()` and `conflict_cleared()`;
- `merge_pending()`, `merged()` and `finished()`;
- `slot_granted()`;
- `archive_filed(ticket)`, `waiting_for(ids)` and `waiting_cleared()`;
- `reopened(...)`, the revised plan of `record_plan`: it drops `done` and, for a new plan, the stale `integration_branch`, `conflict`, `blocked` and `change_merge`.

Rejected: storing a `state` field. It would duplicate the fields an older orch reads and writes, and the two could disagree after a downgrade.

Also rejected: deriving the state at each call site, as today. That is the duplication this change removes.

### Decision 3: No transition is refused yet

A transition method does not check the state it starts from. Today's code reaches some combinations in recovery paths, for example `merged()` after a crash between the merge and the save. Refusing them would change behaviour. The flow engine (F3, `beads-orch-j1ot`) brings checked transitions with the state machines of `flowdef`.

Rejected: checked transitions now. Each refused transition would need a recovery rule, and F3 owns those rules.

### Decision 4: One repository with `get`, `put` and `changes`

`ports/units.py` defines `ChangeRepository`. `store/changes.py` implements it as `StateChanges(s)`, a thin view over the pass's state dict, and `changes(s)` builds it. The operations are:

- `get(db, key) -> ChangeUnit | None`, where `ChangeUnit` is the union of the three record types. It returns `None` when there is no entry or the entry is not a dict, and it creates nothing.
- `put(record) -> ChangeUnit` writes the whole entry: the typed fields in their stored form, `extra`, `version` and `schema`. For an absent entry the record must be at version 1, otherwise at the held version plus one. Any other version raises `StaleRecord`. A field that is `None` or empty and was absent before stays absent, so an entry differs from the disk copy only in the fields the pass changed and in `version`. A held field written back unchanged keeps its stored form. This keeps `integration_branch` and the `tickets` union mergeable.
- `changes(db=None) -> Iterator[ChangeUnit]` yields the records in key order, skipping entries that are not dicts.

The kind follows the key form and `format`, as `slots._records` and `finish_closed_replans` decide it today:
- a `replan/<ticket>` key with format `replan` is a mini change;
- a `bug-batch/<name>` key with format `bugs` is a bug batch;
- every other entry is a change with its stored `format`.

The lookups stay in their modules and become queries over `changes()`: `gitops.change_of`, `replan_record_of`, `held_change`, `resolution_of` and `change_epic` return a record or `None`. `held_change` still needs the question files and the ticket repository, which are legacy, so it cannot move into the store.

The module-level imports of `store/changes.py` are only `core`, `ports`, `config` and `util`, the same set as `store/tickets.py`. `flow.py`, which imports `store.tickets` today, imports `store.changes` the same way.

Rejected: putting the lookups into the repository. `held_change` needs legacy question data, and a store method that reads question files would wrap half of `gitops`.

Also rejected: a write per field. It keeps the field names as strings and gives no point at which a version is checked.

### Decision 5: Callers write through the repository, not into the dict

The 23 functions that take a record dict take a record instead. A function that changes a record writes the next version with `put` and returns it to its caller. Where today's code changes the record and then calls another function that reads it, for example `_change_merge` setting `pending` before `merge_or_hold`, the caller now `put`s first, so the second function reads the new version through the repository. The order of writes and of `save_state` calls stays the same.

Rejected: keeping a mutable dict wrapper. Writes would not go through `put`, so no version could be checked, which was C1's reason for the same choice.

### Decision 6: Malformed fields keep today's reading where safety depends on it

The typed reader of `store/tickets.py` moves into `store/_fields.py` and both stores use it. A value of the wrong type is read as the field's default and logged as `state: <key> <field> malformed (<type>); read as default`, once per key and field per process. Unknown fields go to `extra` and are written back unchanged.

Two fields keep their reading from today:
- `done`: a value that is not a bool reads as its truth value and is logged. Most readers test its truth value today. A done record moves no branch and starts no ticket, so this is the safe side.
- `integration`: reads as `True` only when it is `True`, as every reader checks it today.

A malformed `integration_branch` reads as `None`. `movable` then refuses its branch.

Rejected: raising on a malformed field. A bad local file would then stop the loop.

Also rejected: the default `False` for a malformed `done`. It would reopen a finished change and make its branch movable again.

### Decision 7: Removing the old path

No module other than `state.py` and `store/changes.py` reads or writes the `specs` section by key. `state.py` keeps the section in `_DICT_SECTIONS` and `_FIELD_MERGED_SECTIONS`.

`tests/unit/test_ticket_store_boundary.py` is extended, not copied. Its AST check runs once per section group:
- the C1 group (`tickets`, `reviews`, `pending_reviews`, `index`) exempts `state.py`, `shared.py` and `store/tickets.py`;
- the new group (`specs`) exempts `state.py` and `store/changes.py`.

The receivers that count as the state are the same as in C1, plus the attribute `ctx.s`, which is already covered as `.s`. These do not touch the section and are not flagged: `"specs"` as a folder name in `openspec.py`, `approval.TEST_DIRS` and `cli._SPEC_GLOB_DIR`.

Test fixtures that seed or read `s["specs"]` in the stored layout are kept as they are. That layout is the compatibility contract (REQ-611), and these tests now also show that the store reads it.

Rejected: rewriting every fixture through the repository. It would hide whether today's stored layout is still read, and it would touch 69 files for no added check.

## Invariants

- **No push, branch moves only through `merge_into` and the existing move paths:** no move is added.
  - `gitops.movable` reads the records through the repository. A target is movable only when it is the base branch or the `integration_branch` of an open record.
  - The `allowed` callback of the base merge in `sync_integration` used to read the caller's dict. It now reads the current record with `get` under the branch lock, so the check sees the latest write of this pass.
  - The change merge keeps its path through `merge_into`.
- **A plugin hook never stops the loop:** untouched. `StaleRecord` is a programming error raised in tests, never caught to hide a write.
- **Agent output is untrusted:** no record field becomes code or arguments. A branch name in a record is still checked with `git check-ref-format` before orch creates the branch. Member ids of a mini change still come from one `bd list`, never from a result file.
- **Compatibility:** `orch.toml`, the result file and the Beads orch record are unchanged. The `specs` section keeps its key forms and fields and gains `version` and `schema` per written entry. An older orch keeps them as unknown fields.

## Risks / Trade-offs

- [Wide caller churn in `gitops.py` and `specs.py`] → the tasks go module by module, gitops first, because its signatures change. Each task keeps the existing tests of its modules passing, and the boundary test comes last.
- [A caller that read a dict after another function changed it] → Decision 5: write with `put` first and read through the repository. A stale held record raises `StaleRecord` in the tests instead of losing the write.
- [Truth-value `done` differs from `slots`' `is True` for hand-edited values] → only a non-bool `done` is affected, and it is logged. Today the readers disagree on such values. Afterwards they all read it the same way.
- [`state.json` grows] → two short fields per written record. The Workflow follow-up measures it.
- [Import cycles] → `store/changes.py` imports only `core`, `ports`, `config` and `util` at module level, the same set as `store/tickets.py`.

## Migration Plan

No `orch.toml` change and no action for workspaces. The first write of each record adds `version` and `schema` and stores a list-form `tickets` as a mapping. Rollback: an older orch reads the records as today and keeps the two fields as unknown fields.
