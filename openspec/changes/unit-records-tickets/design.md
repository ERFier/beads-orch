# Design

## Context

ADR-0119 Decision 5 puts the unit records behind repositories in `store/`, over today's storage. `core/units.py` has `UnitKind`, `UnitRef` and `UnitRecord` (`ref`, `state`, `version`, `updated`, `data`, `schema`, `advance`). The state of tickets and reviews lives in four `state.json` sections:

- `tickets`: `<db>:<id>` → an entry dict. `state.tstate` creates it with `attempts`, `review_rounds`, `sendbacks`, `replans` (0), `history` ([]), `findings` and `branch` (null). Callers add more fields: `sent_back`, `questions_at_replan`, `review_tool`, `session`, `last_gate`, `gate_ok`, `target_red`, `created`, `had_defect`, `flaky_gates`, `decision`, `approval`, `approval_summary`, `human_approval` and `review_request`. A review ticket has its own entry here.
- `reviews`: `<db>:<review id>` → the ticket id.
- `pending_reviews`: `<db>:<ticket id>` → `{title, role, desc, started}`, written before `bd create` of a review (`beads-orch-m6ll`).
- `index`: ticket id → db, written by `tstate` and read by `beads.db_of`.

Each pass and each parallel job works on its own copy of the state. `save_state` merges it into the disk document under the state lock with a three-way field merge (`state._merge_fields`): the fields the copy changed win, the disk's other changes survive. After the save, `shared.write` writes the Beads orch record (`v` 1, `SHARED_FIELDS`) of each changed ticket. `shared.adopt` merges a valid Beads record into the local entry under checks (ADR-0081).

## Goals / Non-Goals

**Goals:** typed, versioned records for the Ticket and Review units, one repository that every caller uses, and the removal of `tstate` and of every raw access to the four sections outside the store, with feature parity and compatible storage.

**Non-Goals:** change-level and run-level records (C2, C3); new storage backends; questions and work packages (Q1); state-machine states (F2); typed views of the nested sections; the event version (Decision 6).

## Decisions

### Decision 1: Typed records in `core`, a repository in `store`, its Protocol in `ports`

`core/units.py` gets three frozen dataclasses. `TicketRecord` has `ref` (kind `ticket`), `version`, `schema`, the counters (`attempts`, `review_rounds`, `sendbacks`, `replans`: `int`), `history` (`tuple[str, ...]`), `findings` (`tuple[str, ...] | None`), `branch` (`str | None`), the other scalar fields of the Context, the nested sections as read-only mappings or `None`, and `extra` (a read-only mapping of every other stored field). `ReviewRecord` has the same run fields with `ref` of kind `review` and `review_of` (the ticket id). `PendingReview` has `title`, `role`, `desc` and `started`. Each record has `evolve(**fields)`, which returns the next version with the fields replaced, and `noted(*lines)`, which appends to `history`. `to_unit()` gives the `UnitRecord` view for later services.

`ports/units.py` defines the Protocol `TicketRepository`. `store/tickets.py` implements it as `StateTickets(s)`, a thin view over the pass's state dict `s`. It is the only code that knows the stored layout. Legacy modules build it with `store.tickets.tickets(s)`.

Rejected: one generic `UnitRecord` with an untyped `data` map for tickets. It keeps every key a string at every call site, which is what ADR-0119 wants to end. Also rejected: a class that wraps and mutates the entry dict in place. A write would then not pass through the repository, so no version could be checked.

### Decision 2: The repository's operations keep `tstate`'s semantics

- `ticket(db, tid) -> TicketRecord` returns the record and creates the default entry and the `index` entry when it is missing, as `tstate` does. Every call site that relies on the creation keeps it (for example the review's own entry, whose Beads record carries `review_of`, ADR-0081 Decision 4).
- `get(db, tid) -> TicketRecord | None` reads without creating, for the readers that today use `s.get("tickets", {}).get(k)` (`cli`, `graph`, `flow`, `candidates`, `loop._summarize_waiting`).
- `put(record) -> TicketRecord` writes the whole entry: the typed fields, `extra`, `version` and `schema`. A field that is `None` and was absent before stays absent, so an entry that only changed one field differs from the disk copy in that field and `version`.
- `tickets() -> Iterator[TicketRecord]` in key order, and `db_of(tid) -> str | None` for `beads.db_of`.
- Reviews and pending requests: Decision 5.

Rejected: a write per field (`set(db, tid, field, value)`). It keeps the field names as strings and gives no point at which a version is checked.

### Decision 3: The record `state` is the constant `recorded` until the flow engine

A ticket's lifecycle is its Beads status and labels today, and `flowdef` describes the state machine. Until F2 (`beads-orch-r28a`) drives tickets, `to_unit()` gives the state `recorded`, and the store writes no `state` field.

Rejected: deriving a state from the Beads row. It needs a `bd` call per read and changes nothing a user sees. Also rejected: storing a state now. It would be a second lifecycle beside Beads, with no code that keeps them in step.

### Decision 4: Versions in the pass, and a `version` merge by advances

The entry stores `version`. An entry without it reads as version 1. `put` refuses a record whose version is not the held version plus one and raises `StaleRecord` (a `RuntimeError`), so a caller that wrote with an older copy fails loudly in the tests instead of losing a write. `evolve` and `noted` give exactly that next version.

Across parallel jobs and processes, `save_state` keeps its three-way field merge. Only `version` gets its own rule in `_merge_fields`: when both the copy and the disk moved it from the base, the merge stores `disk + (mine - base)`. The stored version never goes down and counts the writes of both sides.

Rejected: optimistic concurrency against the disk, a `put` that reads `state.json` and refuses on a newer disk version. Copies of the same ticket entry are written side by side today (the review-request sync saves `review_request` from a private copy while other jobs save, `loop._sync_one_review_request`), and the field merge reconciles them. Refusing those writes would change behaviour and needs retry logic in every caller. Also rejected: taking the higher version on a merge. Two jobs that each wrote once would store one write.

### Decision 5: Review records are the review's entry plus its mapping

`review(db, rid) -> ReviewRecord | None` reads the mapping in `reviews` and the review ticket's entry in `tickets`. It returns `None` when no local mapping exists, and `kinds.process_review` keeps its Beads fallback (`shared.review_of`, REQ-412) and then calls `link_review`. `link_review(db, rid, tid)` writes the mapping and creates the review's entry, as `s["reviews"][...] = tid` followed by `tstate(s, db, rid)` does now. `unlink_review(db, rid)` removes the mapping and keeps the entry, as today. `reviews_of(db, tid)` lists the review ids mapped to a ticket, for the recovery's orphan search and for `gitops`.

The pending request is a field of the ticket unit, stored in its own section: `pending_review(db, tid) -> PendingReview | None`, `set_pending_review(db, tid, PendingReview)` and `clear_pending_review(db, tid)`. The order of saves around `bd create` (record, save, create, map, save, label, clear, save) is unchanged, because `kinds` and `loop` keep their `save_state` calls.

Rejected: moving the pending request into the ticket entry. An older orch would not find it for its crash recovery, and the entry would carry it into the Beads record merge.

### Decision 6: Events keep the outbox's version rule

The outbox of A1 (`events-outbox`, design Decision 4 there) numbers a unit's events itself until records exist. A record version is unique only within one copy of the state: two jobs that advance the same ticket from version 7 each hold version 8 until `save_state` merges them (Decision 4). An event keyed `#8` from each would collide, and the outbox would drop the second. This change therefore leaves the outbox's rule in place. The merge service (B1, `beads-orch-ycti`) runs the merge transition in one place and can take the record version there. The backlog ticket `beads-orch-qxuxn` records that.

Rejected: switching the event version now and accepting the collision. It would silently drop a `merged` hook. Also rejected: reading the disk version at publish time. It needs a disk read and a lock inside the merge path, which B1 restructures anyway.

### Decision 7: Malformed stored fields

The store reads each known field with its type. A value of another type (for example `"attempts": "3"`) is read as the field's default, and the store logs `state: <key> <field> malformed (<type>); read as default` once per key and field per process. The raw value is not kept: the next `put` writes the default. An entry that is not a dict is read as a fresh default entry and logged the same way with field `entry`. Unknown fields go to `extra` unchanged and are written back unchanged.

Rejected: raising on a malformed field. Today most callers read with `.get(field, default)` and survive many bad values, and a stop of the loop for a bad local file is worse than a reset counter, which `shared.adopt` restores from Beads.

### Decision 8: Removing the old path

`state.tstate` and the re-export `gitops.tstate` are removed. The callers in the Impact list move to the repository. The helpers that take an entry dict (`kinds.note_run`, `gitops.review_trailers`, `decisions.register_merged`) take a `TicketRecord` and return the next record or a value instead of mutating. `shared.adopt` builds the adopted record with `evolve` and writes it with `put`. `shared.write` and `shared.migrate` read the entries through `tickets()`. `state.py` keeps the sections in `_DICT_SECTIONS` and keeps the merge code.

`tests/unit/test_ticket_store_boundary.py` parses every module of `src/beads_orch` and fails on a subscript or a `get`, `setdefault` or `pop` call with the literal key `tickets`, `reviews`, `pending_reviews` or `index` on a receiver that is the state: a name `s`, `state`, `fresh`, `work`, `disk` or `doc`, an attribute `.s`, or a call of `load_state()`. `state.py`, `shared.py` and `store/tickets.py` are exempt. It also fails on any name `tstate`. A change record's member map (`rec.get("tickets")`) has another receiver and is not flagged.

Rejected: leaving the read-only raw accesses in place. The candidate removes the raw dict access for these kinds, and readers that bypass the store would break silently when C2 or a backend changes the layout.

## Invariants

- **No push, branch moves only through `merge_into`:** untouched. The repository writes only the state dict. `branch` is still a name, and a `branch` from Beads still passes the ref check in `shared.adopt`.
- **A plugin hook never stops the loop:** untouched. No hook call moves. `StaleRecord` is a programming error raised in tests, never caught to hide a write.
- **Agent output is untrusted:** no record field becomes code or arguments. `history` and `findings` stay text, written into prompts as today. The ticket's `TEST:` line is not stored in the record.
- **Compatibility:** `orch.toml`, the result file and the Beads orch record (`v` 1, the same fields) are unchanged. `state.json` keeps its sections and fields and gains `version` and `schema` per written entry. An older orch keeps them as unknown fields, and its saves leave them alone. A newer orch reads an entry without them as version 1, schema 1.

## Risks / Trade-offs

- [Wide caller churn in `kinds.py` and `gitops.py`] → the tasks go module by module. Each task keeps the module's existing tests passing, and the AST guard comes last.
- [Tests compare whole ticket entries] → an entry now also has `version` and `schema`. A test that compares a whole entry adds the two fields or compares through the repository, and still checks the same fields (migration rule 2).
- [A missed in-place mutation] → records are frozen, so mutating one raises at once. `mypy` checks the field types.
- [`state.json` grows] → two short fields per written entry. The Workflow follow-up measures it.
- [Import cycles: `state` imports `beads`, and `beads.db_of` will use the store] → `store/tickets.py` imports only `core`, `ports`, `config` (for `key`) and `util` at module level. A legacy module that would close a cycle imports `store.tickets` inside the function.

## Migration Plan

No `orch.toml` change and no action for workspaces. The first write of each entry adds `version` and `schema`. Rollback: an older orch reads the entries as today and keeps the two fields. Its `tstate` callers do not move them, and a newer orch reads them again.
