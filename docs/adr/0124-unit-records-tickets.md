# ADR-0124: Typed, versioned ticket and review records behind one repository in `store/`

Status: Accepted · Date: 2026-11-05 · Candidate `beads-orch-td2a` · Spec `openspec/changes/unit-records-tickets` · Capability `unit-records` (REQ-587 to REQ-592) · Implements [ADR-0119](0119-target-architecture.md) Decision 5 for the Ticket and Review units · Builds on [ADR-0081](0081-state-in-beads.md) (the Beads orch record and REQ-412) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0133](0133-merge-service.md) (D6): ticket events switch from the outbox rule to the saved record version; [ADR-0144](0144-flow-engine-tickets.md) (D3): records store the flow node instead of constant state 'recorded'.

## Context

This is step C1 of the architecture rework the user approved on 2026-11-05 (~08:20 UTC, ADR-0119). ADR-0119 Decision 5 says that repositories in `store/` read and write the unit records over today's storage (`state.json` and the Beads orch record). The groundwork (`beads-orch-7eqh`) added only `UnitKind`, `UnitRef` and `UnitRecord` in `src/beads_orch/core/units.py`. `src/beads_orch/store/` holds only its `__init__.py`.

Facts on `develop`, 2026-11-05:

- **Untyped state.** Ticket and review state is untyped dicts in four sections of `state.json`:
  - `tickets`: `<db>:<id>` → an entry dict. `state.tstate` creates it with `attempts`, `review_rounds`, `sendbacks`, `replans` (0), `history` ([]), `findings` and `branch` (null). Callers add `sent_back`, `questions_at_replan`, `review_tool`, `session`, `last_gate`, `gate_ok`, `target_red`, `created`, `had_defect`, `flaky_gates`, `decision`, `approval`, `approval_summary`, `human_approval` and `review_request`. A review ticket has its own entry here.
  - `reviews`: `<db>:<review id>` → the ticket id.
  - `pending_reviews`: `<db>:<ticket id>` → `{title, role, desc, started}`, written before `bd create` of a review (`beads-orch-m6ll`).
  - `index`: ticket id → db, written by `tstate` and read by `beads.db_of`.
- **Access from everywhere.** `state.tstate(s, db, tid)` creates and returns a ticket entry. It has 41 call sites in `src/beads_orch`: 15 in `kinds.py`, 15 in `gitops.py`, 3 in `approval.py`, 2 in `reviewreq.py` and one each in `archive.py`, `cli.py`, `loop.py`, `pipeline.py`, `shared.py` and `specs.py`. Another 53 sites in 11 modules read or write these sections by key on the state (`grep` on 2026-11-05), for example `s["reviews"][key(db, rid)] = tid` in `kinds.py` and `loop.py`. The tests call `tstate` at 65 sites in 27 files.
- **No version.** A ticket entry has no version, so no write can be checked against the one it read. ADR-0119 asks for a version that grows by one with every write; the domain-event key `<name>@<unit>#<version>` needs it later.
- **Concurrency today.** Each pass and each parallel job works on its own copy of the state. `save_state` merges it into the disk document under the state lock with a three-way field merge (`state._merge_fields`). After the save, `shared.write` writes the Beads orch record (`v` 1, `SHARED_FIELDS`) of each changed ticket, and `shared.adopt` merges a valid Beads record into the local entry under the checks of ADR-0081.

**No saving is claimed.** The change adds no process start and no `bd` call. It adds two small fields to each written entry; the Workflow follow-up of the change measures how much `state.json` grows.

## Decision

### Decision 1: Typed records in `core`, a repository in `store`, its Protocol in `ports`

`core/units.py` gets three frozen dataclasses:

- `TicketRecord`: `ref` (kind `ticket`), `version: int`, `schema: int`, the counters `attempts`, `review_rounds`, `sendbacks`, `replans` (`int`), `history: tuple[str, ...]`, `findings: tuple[str, ...] | None`, `branch: str | None`, the other scalar fields listed in the Context, the nested sections (`last_gate`, `decision`, `approval`, `approval_summary`, `human_approval`, `review_request`) as read-only mappings or `None`, and `extra` (a read-only mapping of every other stored field).
- `ReviewRecord`: the same run fields with `ref` of kind `review`, plus `review_of: str` (the ticket id).
- `PendingReview`: `title`, `role`, `desc`, `started`.

Each record has `evolve(**fields)` (the next version with the fields replaced; an unknown field name raises `TypeError`), `noted(*lines)` (appends to `history`, next version) and `to_unit() -> UnitRecord` for later services. `StaleRecord(RuntimeError)` lives in `core/units.py` too. The defaults equal today's `tstate` defaults.

`ports/units.py` (new) defines the Protocol `TicketRepository`. `store/tickets.py` (new) implements it as `StateTickets(s)`, a thin view over the pass's state dict `s`, and is the only code that knows the stored layout. Legacy modules build it with `store.tickets.tickets(s)`.

Rejected:
- One generic `UnitRecord` with an untyped `data` map for tickets. It keeps every key a string at every call site, which ADR-0119 wants to end.
- A class that wraps and mutates the entry dict in place. A write would then not pass through the repository, so no version could be checked.

### Decision 2: The repository's operations keep `tstate`'s semantics

```python
class TicketRepository(Protocol):
    def ticket(self, db: str, tid: str) -> TicketRecord: ...  # creates default entry + index entry
    def get(self, db: str, tid: str) -> TicketRecord | None: ...  # reads without creating
    def put(self, record: TicketRecord) -> TicketRecord: ...  # raises StaleRecord
    def tickets(self) -> Iterator[TicketRecord]: ...  # key order
    def db_of(self, tid: str) -> str | None: ...
    def review(self, db: str, rid: str) -> ReviewRecord | None: ...
    def link_review(self, db: str, rid: str, tid: str) -> ReviewRecord: ...
    def unlink_review(self, db: str, rid: str) -> None: ...
    def reviews_of(self, db: str, tid: str) -> list[str]: ...
    def pending_review(self, db: str, tid: str) -> PendingReview | None: ...
    def set_pending_review(self, db: str, tid: str, req: PendingReview) -> None: ...
    def clear_pending_review(self, db: str, tid: str) -> None: ...
```

- `ticket` creates the default entry and the `index` entry when missing, as `tstate` does. Every call site that relies on the creation keeps it (for example the review's own entry, whose Beads record carries `review_of`, ADR-0081 Decision 4).
- `get` serves the readers that use `s.get("tickets", {}).get(k)` today (`cli`, `graph`, `flow`, `candidates`, `loop._summarize_waiting`).
- `put` writes the whole entry: the typed fields, `extra`, `version` and `schema`. A field that is `None` and was absent before stays absent, so an entry that changed one field differs from the disk copy only in that field and `version`.

Rejected: a write per field (`set(db, tid, field, value)`). It keeps field names as strings and gives no point at which a version is checked.

### Decision 3: The record `state` is the constant `recorded` until the flow engine

*Amendment 2026-11-07:* [ADR-0144](0144-flow-engine-tickets.md) Decision 1 does the step this decision waited for: ticket and review entries store the field `node` (the flow node), ticket entries also store the counter `escalations`, and `to_unit()` returns the node instead of `recorded`. A stored entry without `node` gets one derived once from its labels, status and pending review; an older orch keeps both fields as unknown keys.

A ticket's lifecycle stays its Beads status and labels; `flowdef` describes the state machine. Until the flow engine drives tickets (F2, `beads-orch-r28a`), `to_unit()` gives the state `recorded`, and the store writes no `state` field.

Rejected:
- Deriving a state from the Beads row. It needs a `bd` call per read and changes nothing a user sees.
- Storing a state now. It would be a second lifecycle beside Beads, with no code that keeps them in step.

### Decision 4: Versions in the pass, and a `version` merge by advances

The entry stores `version`; an entry without it reads as version 1. `put` refuses a record whose version is not the held version plus one and raises `StaleRecord`, so a caller that writes from an older copy fails loudly in the tests instead of losing a write. `evolve` and `noted` give exactly that next version.

Across parallel jobs and processes, `save_state` keeps its three-way field merge. Only `version` gets its own rule in `_merge_fields`: when both the copy and the disk moved it from the base, the merge stores `disk + (mine - base)`. The stored version never goes down and counts the writes of both sides.

Rejected:
- Optimistic concurrency against the disk (a `put` that reads `state.json` and refuses on a newer disk version). Copies of the same entry are written side by side today (`loop._sync_one_review_request` saves `review_request` from a private copy while other jobs save), and the field merge reconciles them. Refusing those writes would change behaviour and need retry logic in every caller.
- Taking the higher version on a merge. Two jobs that each wrote once would store one write.

### Decision 5: Review records are the review's entry plus its mapping

`review(db, rid)` reads the mapping in `reviews` and the review ticket's entry in `tickets`, and returns `None` when no local mapping exists. `kinds.process_review` keeps its Beads fallback (`shared.review_of`, REQ-412) and then calls `link_review`. `link_review` writes the mapping and creates the review's entry, as `s["reviews"][...] = tid` followed by `tstate(s, db, rid)` does now. `unlink_review` removes the mapping and keeps the entry, as today. `reviews_of` lists the review ids mapped to a ticket, for the recovery's orphan search and for `gitops`.

The pending request is a field of the ticket unit stored in its own section, read and written through `pending_review`, `set_pending_review` and `clear_pending_review`. The order of saves around `bd create` (record, save, create, map, save, label, clear, save) is unchanged, because `kinds` and `loop` keep their `save_state` calls.

Rejected: moving the pending request into the ticket entry. An older orch would not find it for its crash recovery, and the entry would carry it into the Beads record merge.

### Decision 6: Events keep the outbox's version rule

**Amendment (2026-11-06, `beads-orch-s624l.3`):** [ADR-0133](0133-merge-service.md) Decision 5 does the switch this decision left to the merge service: ticket events now carry the version saved by their transition, so this decision no longer applies to ticket events.

The outbox of A1 (`events-outbox`, its design Decision 4) numbers a unit's events itself until records exist. A record version is unique only within one copy of the state: two jobs that advance the same ticket from version 7 each hold version 8 until `save_state` merges them (Decision 4). An event keyed `#8` from each would collide, and the outbox would drop the second. This decision therefore leaves the outbox's rule in place. The merge service (B1, `beads-orch-ycti`) runs the merge transition in one place and can take the record version there; the backlog ticket `beads-orch-qxuxn` records that.

Rejected:
- Switching the event version now and accepting the collision. It would silently drop a `merged` hook.
- Reading the disk version at publish time. It needs a disk read and a lock inside the merge path, which B1 restructures anyway.

### Decision 7: Malformed stored fields

The store reads each known field with its type. A value of another type (for example `"attempts": "3"`) is read as the field's default, and the store logs `state: <key> <field> malformed (<type>); read as default` once per key and field per process. The raw value is not kept: the next `put` writes the default. An entry that is not a dict is read as a fresh default entry and logged the same way with field `entry`. Unknown fields go to `extra` unchanged and are written back unchanged.

Rejected: raising on a malformed field. Most callers read with `.get(field, default)` today and survive many bad values; stopping the loop for a bad local file is worse than a reset counter, which `shared.adopt` restores from Beads.

### Decision 8: Removing the old path

`state.tstate` and the re-export `gitops.tstate` are removed. The callers move to the repository: `kinds.py`, `gitops.py`, `approval.py`, `reviewreq.py`, `archive.py`, `cli.py`, `loop.py`, `pipeline.py`, `specs.py`, `beads.py`, `candidates.py`, `flow.py`, `graph.py`. The helpers that take an entry dict (`kinds.note_run`, `gitops.review_trailers`, `decisions.register_merged`) take a `TicketRecord` and return the next record or a value instead of mutating. `shared.adopt` builds the adopted record with `evolve` and writes it with `put`. `shared.write` and `shared.migrate` read the entries through `tickets()`; `record_of`, `parse`, `SHARED_FIELDS` and the record format are unchanged. `state.py` keeps the sections in `_DICT_SECTIONS` and keeps the merge code.

`tests/unit/test_ticket_store_boundary.py` parses every module of `src/beads_orch` and fails on a subscript or a `get`, `setdefault` or `pop` call with the literal key `tickets`, `reviews`, `pending_reviews` or `index` on a receiver that is the state: a name `s`, `state`, `fresh`, `work`, `disk` or `doc`, an attribute `.s`, or a call of `load_state()`. `state.py`, `shared.py` and `store/tickets.py` are exempt. It also fails on any name `tstate`. A change record's member map (`rec.get("tickets")`) has another receiver and is not flagged.

Rejected: leaving the read-only raw accesses in place. Readers that bypass the store would break silently when C2 or a storage backend changes the layout.

## Requirements

| Id | Requirement | Capability |
|----|-------------|------------|
| REQ-587 | Ticket and review records are typed | unit-records |
| REQ-588 | One repository reads and writes ticket and review records | unit-records |
| REQ-589 | A record's version grows by one with every write | unit-records |
| REQ-590 | Records keep today's storage | unit-records |
| REQ-591 | Review records and pending review requests go through the repository | unit-records |
| REQ-592 | No module reads or writes ticket state by key | unit-records |

## Invariants

- **No push; branch moves only through `merge_into`:** untouched. The repository writes only the state dict. `branch` is still a name, and a `branch` from Beads still passes the ref check in `shared.adopt`.
- **A plugin hook never stops the loop:** untouched. No hook call moves. `StaleRecord` is a programming error raised in tests, never caught to hide a write.
- **Agent output is untrusted:** no record field becomes code or arguments. `history` and `findings` stay text, written into prompts as today. The ticket's `TEST:` line is not stored in the record.
- **Compatibility:** `orch.toml`, the result file and the Beads orch record (`v` 1, the same fields) are unchanged. `state.json` keeps its sections and fields and gains `version` and `schema` per written ticket entry. An older orch keeps them as unknown fields, and its saves leave them alone. A newer orch reads an entry without them as version 1, schema 1.
- **No runtime dependency** (ADR-0004): `core`, `ports` and `store` use the standard library only.

## Rejected alternatives

Each decision above lists its own rejected alternatives. In short: a generic untyped `UnitRecord` for tickets, an in-place mutating wrapper, per-field writes, a derived or stored state machine state, optimistic concurrency against the disk, max-version merges, switching the event version now or reading the disk version at publish time, a pending request inside the ticket entry, raising on malformed fields, and keeping read-only raw accesses.

## Consequences and risks

- **Wide caller churn in `kinds.py` and `gitops.py`.** The tasks go module by module; each keeps the module's existing tests passing, and the AST guard comes last.
- **Tests that compare whole ticket entries** now also see `version` and `schema`. Such a test adds the two fields or compares through the repository, and still checks the same fields; no test is weakened or removed.
- **A missed in-place mutation** raises at once, because records are frozen; `mypy` checks the field types.
- **`state.json` grows** by two short fields per written entry. The Workflow follow-up measures it.
- **Import cycles** (`state` imports `beads`, and `beads.db_of` will use the store): `store/tickets.py` imports only `core`, `ports`, `config` (for `key`) and `util` at module level. A legacy module that would close a cycle imports `store.tickets` inside the function.
- **Two version notions for a while.** Record versions exist, but event keys keep the outbox's own numbering until B1 (Decision 6, `beads-orch-qxuxn`).
- **Security:** no new risk. The records hold only data orch already stores, no field becomes code or arguments, and `branch` keeps its ref check. The security index lines are owned by the security-architect ticket of this change.

## Implementation guidance

Order (one ticket each, from `openspec/changes/unit-records-tickets/tasks.md`):

1. Record types in `core/units.py` (Decisions 1, 3, 7); tests in `tests/unit/test_core_vocabulary.py`.
2. `ports/units.py`, `store/tickets.py`, and the `version` merge in `state._merge_fields` (Decisions 2, 4, 5, 7); tests in `tests/unit/test_ticket_store.py` (new) and `tests/unit/test_state.py`. `tstate` stays until step 4.
3. Move the callers: `shared.py`/`beads.py`; `kinds.py`; `gitops.py`/`decisions.py`/`archive.py`; `approval.py`/`reviewreq.py`/`pipeline.py`/`specs.py`; `loop.py`/`cli.py`/`candidates.py`/`flow.py`/`graph.py`. Each moves its tests' `tstate` sites and keeps every assertion.
4. Remove `tstate`; add `tests/unit/test_ticket_store_boundary.py` (Decision 8).
5. Docs: `docs/architecture.md` (module map, state table), `docs/architecture-target.md` (C1 done), fragment `changelog.d/+beads-orch-td2a.changed.md`.

Error paths: a stale `put` raises `StaleRecord` and changes nothing; a malformed field or a non-dict entry reads as the default and logs once per key and field per process; an unknown `evolve` field raises `TypeError`.

## Migration

No `orch.toml` change and no action for workspaces. The first write of each ticket entry adds `version` and `schema` (1). Rollback: an older orch reads the entries as today and keeps the two fields; its `tstate` callers do not move them, and a newer orch reads them again.

Out of scope: change-level records (C2, `beads-orch-xnby`), run-level records (C3, `beads-orch-yb73`), new storage backends (`beads-orch-8qeq`, `beads-orch-iefq`, `beads-orch-7y42`), questions and work packages (Q1, `beads-orch-491p`), and typed views of the nested sections, which stay read-only mappings owned by `approval.py`, `reviewreq.py`, `decisions.py` and `gitops.py`.
