# Proposal

## Why

- **Step C1 of the approved rework.** The user approved the architecture rework on 2026-11-05 (~08:20 UTC, ADR-0119). ADR-0119 Decision 5 says that repositories in `store/` read and write the unit records over today's storage (`state.json` and the Beads orch record). The groundwork (`beads-orch-7eqh`) added only `UnitKind`, `UnitRef` and `UnitRecord` in `src/beads_orch/core/units.py`. `src/beads_orch/store/` holds only its `__init__.py` (`beads-orch-td2a`).
- **Code facts (develop, 2026-11-05).** Ticket and review state is untyped dicts in four sections of `state.json`: `tickets` (one entry per ticket and per review ticket), `reviews` (review id → ticket id), `pending_reviews` (a review request recorded before `bd create`) and `index` (ticket id → database). `state.tstate(s, db, tid)` creates and returns a ticket entry. It has 41 call sites in `src/beads_orch`: 15 in `kinds.py`, 15 in `gitops.py`, 3 in `approval.py`, 2 in `reviewreq.py` and one each in `archive.py`, `cli.py`, `loop.py`, `pipeline.py`, `shared.py` and `specs.py`. Another 53 sites in 11 modules read or write these sections by key on the state (`grep` on 2026-11-05), for example `s["reviews"][key(db, rid)] = tid` in `kinds.py` and `loop.py`. The tests call `tstate` at 65 sites in 27 files.
- **No version exists.** A ticket entry has no version, so no write can be checked against the one it read. ADR-0119 asks for a version that grows by one with every write. The domain-event key `<name>@<unit>#<version>` needs it later.

**No saving is claimed.** The change adds no process start and no `bd` call. It adds two small fields to each entry that is written. The Workflow follow-up measures how much `state.json` grows.

Candidates: beads-orch-td2a

Coverage: beads-orch-td2a full

## What Changes

- **Typed records (REQ-587).** `core/units.py` gets `TicketRecord`, `ReviewRecord` and `PendingReview`, frozen dataclasses with typed fields for every field the code uses today, plus `extra` for any other stored field. A stored field of the wrong type is read as its default and logged once.
- **One repository (REQ-588).** `store/tickets.py` gets `StateTickets`, the repository over the pass's state. `ports/units.py` gets its Protocol `TicketRepository`. It reads, creates and writes ticket and review records, the `index` entry and the pending review request. The Beads orch record is still written by `shared.write` after `save_state`, and read back by `shared.adopt`, which now writes through the repository.
- **Versions (REQ-589).** Each write stores the record with `version` one more than the record it replaces. A write based on an older version is refused with `StaleRecord`. `save_state` keeps its three-way field merge. When the pass's copy and the disk copy both moved `version`, it stores the disk version plus the pass's own advances, so the stored version never goes down and counts every write.
- **Compatible storage (REQ-590).** The four sections keep their names, keys and fields. Each written ticket entry gains `version` and `schema` (1). An entry without them reads as version 1, schema 1. An older orch keeps the two fields as unknown fields. The Beads orch record (`v` 1) is unchanged.
- **Reviews (REQ-591).** A review record is the review ticket's own entry in `tickets` plus its mapping in `reviews`. The repository links, finds and unlinks a review, and records and clears a pending review request. The Beads fallback `review_of` (REQ-412) and the crash recovery of pending reviews keep their rules.
- **The old path is removed (REQ-592).** `state.tstate` and its re-export `gitops.tstate` are removed. No module outside `state.py`, `shared.py` and `store/tickets.py` reads or writes the four sections by key. An AST test in the gate enforces this.
- **Docs.** ADR-0124, `docs/architecture.md` (module map, state table), `docs/architecture-target.md` (C1 done) and a `changed` fragment.

New:
- state: the fields `version` and `schema` of every written entry of the `tickets` section of `state.json`;
- core: `TicketRecord`, `ReviewRecord`, `PendingReview` and `StaleRecord`;
- port: `TicketRepository` (`ports/units.py`); store: `StateTickets` (`store/tickets.py`);
- log line: `state: <key> <field> malformed (<type>); read as default`.

No new `orch.toml` key, CLI command, hook event, Beads label, metadata key, result-file field or dependency. No user-visible mechanism is added or changed, so no guide page or feature registration changes (proposer rule 7).

Out of scope:
- The change, mini change, bug batch, archive and resolution records (C2, `beads-orch-xnby`), and pipeline runs, release runs, rankings and proposals (C3, `beads-orch-yb73`). The `specs`, `pipeline`, `candidates` and `approvals` sections stay as they are. A change record's own `tickets` member map is not the `tickets` section and is not touched.
- New storage backends (`beads-orch-8qeq`, `beads-orch-iefq`, `beads-orch-7y42`).
- Questions and work packages (Q1, `beads-orch-491p`): `wps` and the question files stay as they are.
- A state-machine state: until the flow engine drives tickets (F2, `beads-orch-r28a`), a record's `state` is the constant `recorded` and is not stored. Beads status and labels stay the lifecycle (design Decision 3).
- The event version: the outbox of A1 keeps its provisional version rule for events. A record version is not yet unique at publish time, because parallel jobs write copies that `save_state` merges (design Decision 6). The backlog ticket `beads-orch-qxuxn` hands this to the merge service (B1, `beads-orch-ycti`).
- Typed views of the nested sections `approval`, `approval_summary`, `review_request`, `decision` and `last_gate`. They stay read-only mappings owned by `approval.py`, `reviewreq.py`, `decisions.py` and `gitops.py`.

## Capabilities

### New Capabilities

- `unit-records`:
  - Ticket and review records are typed (REQ-587).
  - One repository reads and writes ticket and review records (REQ-588).
  - A record's version grows by one with every write (REQ-589).
  - Records keep today's storage (REQ-590).
  - Review records and pending review requests go through the repository (REQ-591).
  - No module reads or writes ticket state by key (REQ-592).

### Modified Capabilities

None. `shared-state` keeps its requirements: the Beads record, its checks and the review fallback behave as specified, now under the repository.

## Impact

- **Code:**
  - `core/units.py`: `TicketRecord`, `ReviewRecord`, `PendingReview`, `StaleRecord`.
  - `ports/units.py` (new): the Protocol `TicketRepository`.
  - `store/tickets.py` (new): `StateTickets` over `state.json` sections `tickets`, `reviews`, `pending_reviews` and `index`.
  - `state.py`: `tstate` removed; `_merge_fields` merges `version` by advances.
  - `shared.py`: `adopt` and `migrate` through the repository; `write` and the record format unchanged.
  - Callers move to the repository: `kinds.py`, `gitops.py`, `approval.py`, `reviewreq.py`, `archive.py`, `cli.py`, `loop.py`, `pipeline.py`, `specs.py`, `beads.py`, `candidates.py`, `flow.py`, `graph.py`; `decisions.register_merged`, `gitops.review_trailers` and `kinds.note_run` take a `TicketRecord` instead of the entry dict.
- **Tests:**
  - `tests/unit`: the record types, `StateTickets` on an in-memory state (create, read, write, stale write, index, reviews, pending reviews, malformed fields, compatibility), the `version` merge of `save_state`, and the AST guard.
  - `tests/unit` and `tests/integration`: the 65 `tstate` sites in tests move to the repository and still check the same thing. No test is weakened or removed.
  - No e2e test: no loop behaviour changes. `tests/e2e/test_flow.py` passes with its two `tstate` sites moved.
- **Invariants:** no push, tag or branch move is added. Merges still go only through `merge_into`. Hooks are untouched. Agent output stays untrusted: no record field becomes code or arguments, and `branch` from Beads keeps its ref check (design "Invariants").
