# ADR-0133: Ticket merges run through one merge service with a `MergeSpec`; one epilogue serves every merge; ticket events carry the saved record version

Status: Accepted · Date: 2026-11-06 · Candidates `beads-orch-ycti` and `beads-orch-qxuxn` · Spec `openspec/changes/merge-service` (capability `merge-service`, REQ-620 to REQ-624; modified REQ-585) · Implements [ADR-0119](0119-target-architecture.md) Decision 3 (step B1) for the two ticket merge kinds `ticket-into-base` and `ticket-into-change-branch` · Amends [ADR-0119](0119-target-architecture.md) Decision 3 (epilogue order close, transition, emit), [ADR-0122](0122-events-outbox.md) Decision 4 (ticket events take the saved record version) and [ADR-0124](0124-unit-records-tickets.md) Decision 6 (done by this step) · Builds on [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) and [ADR-0125](0125-ports-tracker-vcs.md) (branches move only through `merge_into`) and [ADR-0129](0129-event-reactions.md) (reactions are subscribers)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0137](0137-merge-service-changes.md): non-goal changed: bug batch merge moves in B2, not B3; [ADR-0140](0140-merge-service-rest.md) (D4): finish_merged recovery replaced by MergeService.resume of a saved step; [ADR-0163](0163-gitops-gate-split.md) (D3): adapters/gate.py GitGateRunner replaced by app.gate.TicketGate.

## Context

This is step B1 of the architecture rework. The user approved the rework on 2026-11-05 (~08:20 UTC, ADR-0119). ADR-0119 Decision 3 asks for one `services.merge.MergeService.merge(unit, MergeSpec)` that runs the fixed sequence of every merge kind. Steps A1 (events, ADR-0122), C1 (ticket records, ADR-0124), P1 (Tracker and Vcs ports, ADR-0125) and A2 (event reactions, ADR-0129) are done. This step moves the two ticket merges onto the service (candidate `beads-orch-ycti`) and switches ticket events to the saved record version (candidate `beads-orch-qxuxn`). The change merge and the mini change follow in B2 (`beads-orch-ox4y`), the release merges, the merge-back, the bug batch and the resolution flow in B3 (`beads-orch-un4i`).

The layer rules of `docs/architecture-target.md` apply: a service imports only `core`, `ports` and `services`, starts no process and touches no file; `store` and `adapters` may wrap legacy modules; `app` is the composition root, and only the legacy modules (`loop`, `cli`, `gitops`, `kinds`) import it.

Facts behind this decision (proposal "Why", develop, 2026-11-06):

- `gitops.py` has 4556 lines. `gitops.do_merge` (lines 2356–2484) runs the ticket merges into the base and into a change branch. Its change-epic branch hands over to `_merge_change` (lines 2689–2764), which repeats the same loop: sync, pin the head, check the approved tip, gate, `merge_into`, retry once when the target moved.
- The shared epilogue `_after_merge` is called at **3 sites**: the ticket merge in `do_merge`, the crash recovery `finish_merged` and `_finish_change_merge`.
- `do_merge` is called at **3 sites in `loop.py`** and named in **26 test files (155 lines)**. `flowdef` names it as the implementation of **4 nodes**.
- **The event version is still provisional for tickets.** ADR-0122 Decision 4 numbers a unit's events from the outbox until records exist. C1 kept that rule (ADR-0124 Decision 6): every job saves its own copy of the state, `save_state` merges a record's `version` by advances (`disk + mine - base`), so two copies can hold the same in-memory version, two jobs could both publish `#8`, and the outbox would drop the second. ADR-0124 left the switch to the merge service, which runs the merge transition in one place (`beads-orch-qxuxn`).

Today `gitops.do_merge(db, tid, s, target=None, *, decided=None, approved=False)` does this for a ticket that is not a change epic:

1. It refuses a target that `movable` rejects (`ValueError`).
2. It runs the pre-merge checks, each returning a kind: open sub-tickets (`children`); a held change (`change`); the base sync of the ticket's change branch (`change`/`moved`); the active proposal's folder and coverage (`proposal`); the decision record (`env`).
3. It runs at most two attempts. Each attempt runs `ensure_base` (`conflict`), pins the head, checks the pinned head against the accepted tip (`moved`/`approval-moved`), gates with `_gate_of` in scope `full` or `integration` (`gate`/`env`), checks that the branch did not move meanwhile (`moved`) and calls `vcs(db).merge_into`. A target that moved during the gate is journalled as `gate_discarded` and retried once, then returns `moved`.
4. On success it runs `_after_merge`: registers the decision and drops the labels `ready-to-merge` and `needs-human`; closes the ticket (a failure is logged and returns False); logs `merged into` and publishes `UnitMerged` and `UnitClosed` (plus `ChangeArchived` for an archive ticket).
5. Then it finishes a replan (`_finish_replan`) and removes the worktree.

Tests monkeypatch `gitops` attributes (`ensure_base`, `_gate_of`, `vcs`, `bd_close`, `issue`, …) and call `gitops.do_merge` directly.

**No saving is claimed.** The change adds no process start, `bd` call or git call. The merge transition adds **one `state.json` save per ticket merge and per no-change close**, before the events are published. The Workflow follow-up of the change measures it (median pass time, median time from `ready-to-merge` to the close).

**Coverage of the candidates.** `beads-orch-ycti`: full. `beads-orch-qxuxn`: full.

Goals: one service runs the ticket merges into the base and into a change branch, in the fixed order, with today's results and texts; `MergeSpec` describes these two kinds as data, so B2 and B3 add their kinds as specs, not as new sequences; the ticket body of `do_merge` and `_after_merge` are removed and one epilogue remains for every caller; ticket events carry a ticket record version that no other copy of the state can store.

Non-goals: the change merge's sequence and the mini change (B2); release merges, merge-back, bug batches and the resolution flow (B3; a resolution ticket's own merge into its change branch already runs through `do_merge`, so it moves with the ticket path, but its parity row stays an xfail until B3); the hold decision before the merge queue (`merge_or_hold`, `hold_for_approval`); event versions of change and run units; moving `gitops` functions into other modules (adapters call them through the module attribute).

*Amendment 2026-11-06:* amended by [ADR-0137](0137-merge-service-changes.md) Decision 5: the bug batch's merge into the base moves in B2 with the change merge, because both run through `_merge_change`; the bug batch's pipeline steps (`pipeline._bug_batch`, `close-candidates` for a batch) stay in B3.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/merge-service`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/merge-service). The ADDED requirements have the reserved ids REQ-620 to REQ-624 of the new capability `merge-service`. Their index lines in the security requirements are a follow-up of the security architect.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-620 | One merge service runs the ticket merges in a fixed order | merge-service | ADDED |
| REQ-621 | A MergeSpec describes each ticket merge kind | merge-service | ADDED |
| REQ-622 | The old ticket merge path is removed and one epilogue remains | merge-service | ADDED |
| REQ-623 | Ticket events carry the saved ticket record version | merge-service | ADDED |
| REQ-624 | The parity matrix checks the ticket merge kinds | merge-service | ADDED |
| REQ-585 | Merges, no-change closes and archives emit domain events (the scenarios "Ticket merge" and "Second merge of a reopened ticket" name the saved record version instead of `#1` and `#2`) | domain-events | MODIFIED |

## Decision

### Decision 1: The service owns the sequence; the spec is data

`services/merge.py`:

```python
class MergeService:
    def __init__(
        self,
        vcs: Vcs,
        gate: GateRunner,
        tracker: Tracker,
        tickets: TicketRepository,
        effects: MergeEffects,
        publish: Callable[..., None],
        log: Callable[[str], None],
    ) -> None: ...
    def merge(self, unit: UnitRef, spec: MergeSpec) -> MergeResult: ...
    def finish(self, unit: UnitRef, spec: MergeSpec, commit: str) -> bool: ...
```

`merge` runs these steps in order: `effects.check` (pre-merge checks), then up to `1 + spec.conflict.retries` attempts of sync, pin, approval check, gate, unchanged-head check and `vcs.merge_into`, then `finish`. `finish` is the epilogue (Decision 4). `MergeResult` holds `ok`, `why` and `kind`, with today's kinds and texts. `do_merge` returns it as the tuple `(ok, why, kind)`.

A step that today returns early returns the same kind and text from the service. The order inside an attempt is today's order. The steps of ADR-0119 Decision 3 map like this: sync → `vcs.sync`; gate scope → `spec.gate_scope`; gate → `gate.run`; approval → the pinned-head check against `spec.approval`; `merge_into` → `vcs.merge_into`; emit, transition, close → `finish`.

Rejected:

- **A class per merge kind with overridden steps.** Each kind would grow its own sequence again, which is the drift ADR-0119 removes.
- **Moving the pre-merge checks into the service.** They read the proposal, the change records and Beads children. Those are legacy reads that a service may not import, so they stay behind the `MergeEffects` port.

### Decision 2: `MergeSpec` and the two ticket specs

`core/merge.py` holds only frozen dataclasses and enums (standard library only):

- `MergeKind(StrEnum)`: the eight names of the parity matrix. Only `ticket-into-base` and `ticket-into-change-branch` are built in this step.
- `ApprovalPolicy`: `accepted: frozenset[str] | None` (the decided or approved tip; `None` means any head) and `approved: bool` (a human approval; a moved head gives `approval-moved`, otherwise `moved`).
- `ConflictHandling`: `retries: int` (1) and `moved_kind: str` (`moved`).
- `AfterEffects`: `close_reason: str`, `decision_scope: str` (`base` or `change:<name>`), `change_key: str` (or empty), `change_merge: bool`, `what: str` (the log prefix) and `finish_replan: bool`.
- `MergeSpec`: `kind: MergeKind`, `db: str`, `source: str` (branch), `target: str`, `checkout: str | None` (the worktree path, or `None` for a detached one), `gate_scope: Literal["full", "integration"]`, `sync: Literal["base", "none"]` (`base` = bring the target into the source checkout, refuse a dirty one), `approval: ApprovalPolicy`, `conflict: ConflictHandling` and `after: AfterEffects`.
- `MergeResult`: `ok: bool`, `why: str`, `kind: str`.

`app/merge.py` builds the ticket specs with today's rules: `ticket_base` gives the target, `_worktree_of` the checkout and branch; the scope is `integration` for a change member whose target is not the base, otherwise `full`; the decision scope is `change:<name>` for such a member, otherwise `base`; `decided` and `approved` become the approval policy. A change member gets kind `ticket-into-change-branch` and its change key `<db>:<folder of the change>`; every other ticket gets `ticket-into-base`.

The refusal of a target that `movable` rejects stays a `ValueError` raised before the spec is built.

Rejected: **callables inside `MergeSpec` for the per-kind effects.** The spec would stop being data. Tests could no longer compare specs, and the parity probe could not build them without the legacy modules.

### Decision 3: Ports for the legacy steps

The service reaches the outside world only through ports:

- `Vcs` (`ports/vcs.py`), two methods added: `sync(checkout: str | None, target: str) -> SyncOutcome` (a frozen dataclass with `state: str` and `paths: tuple[str, ...]`) wraps `gitops.ensure_base`; `head(rev: str, at: str | None = None) -> str` wraps `gitops._head`. `merge_into` is unchanged. It stays the only branch mover (ADR-0019, ADR-0125).
- `GateRunner` (`ports/gate_runner.py`): `GateOutcome` gains `why: str = ""` (today's failure text); `failure` carries `env` or `code`. `adapters/gate.py` (new) `GitGateRunner` wraps `gitops._gate_of` with `merge=True` and `changed_base=refs/heads/<target>` and maps its `(ok, why, kind)` to `GateOutcome`. The request carries the pass state as an opaque context object held by the adapter, not by the service.
- `Tracker.close`, `Tracker.remove_label`: unchanged.
- `TicketRepository.commit` (Decision 5).
- `MergeEffects` (new, `ports/merge.py`, a `Protocol`), implemented in `app/merge.py` over `gitops`:
  - `check(spec: MergeSpec) -> MergeResult | None`: the pre-merge checks in today's order;
  - `discarded(spec: MergeSpec, commit: str, reason: str) -> None`: the `gate_discarded` journal line;
  - `before_close(spec: MergeSpec) -> None`: register the decision and run the kind's own effect, for example the test budget of a change merge;
  - `after_close(spec: MergeSpec) -> None`: finish a replan and remove the worktree;
  - `extra_events(spec: MergeSpec, commit: str) -> tuple[Event, ...]`: `ChangeArchived` for an archive ticket.

The adapters call `gitops` functions through the module attribute at call time (`gitops._gate_of(...)`, not a name bound at import). So the existing monkeypatches of the tests keep working.

Rejected: **passing `gitops` functions into the service as plain callables.** That gives the service an untyped legacy surface that no contract test or fake can follow.

### Decision 4: One epilogue, in today's observable order

`finish(unit, spec, commit)` does the following:

1. `effects.before_close`, then drop `ready-to-merge` and `needs-human`;
2. `tracker.close(reason)`. On failure it logs `could not close the ticket after the merge` and returns False, and nothing is published and no transition is written;
3. log `<tid>: <what>merged into <db>/<target>`;
4. the transition (Decision 5);
5. publish `UnitMerged`, `UnitClosed` (outcome `merged`) and `effects.extra_events`;
6. `effects.after_close`.

A publish error is caught and logged as today; the merge still returns ok.

ADR-0119 Decision 3 lists "emit `UnitMerged`, transition, close". That order would publish for a ticket whose close failed (REQ-585 "Failed close") and would call the `merged` hook before the close. **This ADR amends ADR-0119 Decision 3 to close, transition, emit.**

`gitops.finish_merged` (recovery) calls `finish` with the ticket spec and the target's tip. `_finish_change_merge` calls `finish` with a change spec built in `app/merge.py`: kind `change-merge`, `change_merge=True` and the test budget as its `before_close`. The change merge's own sequence stays in `_merge_change` until B2. This keeps one epilogue, as migration rule 1 of ADR-0119 requires.

*Amendment 2026-11-06:* amended by [ADR-0140](0140-merge-service-rest.md) Decision 5: `gitops.finish_merged` is removed; the recovery is `MergeService.resume` of the merge step saved before `merge_into`, at start and at every pass.

Rejected: **keeping `_after_merge` for the change merge until B2.** There would be two live epilogues that must publish the same events.

### Decision 5: Ticket events take the saved record version

The transition is one ticket record write:

- the merge: `noted("Merged into <target> at <commit12>")`;
- the no-change close of `kinds`: the write it already makes (the history line `No change over <base>`).

`TicketRepository.commit(record: TicketRecord) -> TicketRecord` puts the record and saves the pass's copy of the state with `save_state`. It returns the record with the `version` that this save stored. The events of the transition carry that version.

The saved version is unique: saves run one at a time under the state lock; a save that contains an advance of the entry stores `disk + (mine - base) > disk`; so the stored version of an entry grows strictly with every save that writes it, and no two transitions save the same version. In-memory versions of other copies are never used for events.

`EventBus.publish` keeps a version above 0 that the caller sets. For version 0 it applies ADR-0122 Decision 4. Ticket events always carry a saved version. Change and run events keep 0 until their records give a saved version. A key already stored is logged as `events: <key> already stored; not published again`.

**This ADR amends ADR-0122 Decision 4** (ticket events take the saved record version; the outbox rule stays for units without records, and the bus keeps a caller's version above 0) **and completes ADR-0124 Decision 6** (the switch it left to B1 is done by this step).

Rejected:

- **The in-memory record version** (ADR-0124 Decision 6: two jobs can hold the same version).
- **Reading the disk version at publish time without a save.** The version would not match any stored record write, and a later save could store it again.
- **The record version only for merge events, with the no-change close kept on the outbox rule.** Both publish `UnitClosed` of the same ticket, so the two numberings could collide.

### Decision 6: `do_merge` stays as the entry point

`gitops.do_merge` keeps its signature, return value and docstring contract. Its body becomes:

- `ValueError` for a target that may not move;
- the change-epic branch (`_merge_change`, B2);
- otherwise `app.merge.merge_ticket(db, tid, s, target, decided=..., approved=...)`.

The 3 `loop.py` call sites, the 4 `flowdef` nodes and the tests keep calling `do_merge`.

Rejected: **switching the callers to `app.merge` now.** `gitops` would stay the change-merge entry point anyway (B2), and 26 test files would change for no behavioural gain.

### Decision 7: The parity rows and the boundary guard

- `tests/unit/test_architecture_parity.py`: `merge_events(kind)` builds the service with in-memory fakes of the six ports for the two ticket kinds and returns the `UnitMerged` events it published. Their two rows lose the xfail marker. The other kinds still raise `NotImplementedError`, and their rows stay strict xfails (one marker per parameter).
- `tests/unit/test_merge_service_boundary.py` (new) scans `src/beads_orch` with `ast`:
  - `merge_into` is called only in `services/merge.py`, `adapters/git.py` and the paths of B2 and B3 (`gitops._merge_change`, `pipeline.py`, listed by name with their step);
  - `bd_close` and `tracker.close` with a `Merged into` reason are called only in `services/merge.py`;
  - `_after_merge` does not exist.

Rejected: **no guard.** Rule 1 (no second live path) would then rest on review alone.

### What this amends

- [ADR-0119](0119-target-architecture.md) Decision 3: implemented for `ticket-into-base` and `ticket-into-change-branch` (B1); the epilogue order is close, transition, emit instead of emit, transition, close. B2 (`beads-orch-ox4y`) and B3 (`beads-orch-un4i`) add the other kinds as specs.
- [ADR-0122](0122-events-outbox.md) Decision 4: ticket events carry the version their transition's save stored; the outbox rule stays for units without records (changes, runs), and the bus keeps a caller's version above 0.
- [ADR-0124](0124-unit-records-tickets.md) Decision 6: done by this step; ticket events no longer use the outbox rule.

## Invariants

- **Branch moves.** Only `GitVcs.merge_into` moves a target, now reached through the Vcs port. No new branch move, push or tag is added.
- **Hooks never stop the loop.** The epilogue catches publish errors, and subscribers stay behind the bus (ADR-0122 Decision 5).
- **No push.** Unchanged. `push_review_branch` is not on this path.
- **Untrusted data.** No ticket text becomes a command. The gate command still comes from `gitops.test_cmd` inside the adapter.
- **Compatibility.** `orch.toml`, the result file, the hook names and arguments, the notification events and texts, the journal line types and the results of `do_merge` are unchanged.

## Consequences and risks

- **Monkeypatched names.** Mitigation: the adapters call `gitops` through the module attribute, and the existing tests run unchanged in what they check.
- **One more save per merge.** The state is saved once more per ticket merge and no-change close, under the state lock. This is accepted as small next to the gate. No saving is claimed; the Workflow follow-up measures pass time.
- **Old outbox entries.** An entry stored under the outbox rule before the upgrade (for example `UnitClosed@ticket:r:t#2`) could share a key with a saved version of the same ticket. This only applies within 7 days after the upgrade (REQ-586 prune), only for a ticket with a pending or recent entry, and only when the saved version equals that number. The outbox then stores nothing (REQ-581), as today for any repeated key. The bus logs `events: <key> already stored; not published again`, so the case is visible; the Workflow follow-up reports each case, and any case after the first 7 days is a bug.
- **A spec that is too wide.** B2 and B3 may add fields. `MergeSpec` is internal, so it is not a compatibility surface.
- **Versions of one ticket can skip numbers.** Other record writes also advance the version, so a ticket's event versions are increasing but not consecutive; `docs/extending.md` says so.
- **Security.** No new subprocess, git operation, push, input or plugin-loading path. The threat-model and requirement-index lines are the security architect's follow-up; no new risk id is expected because branches still move only by `GitVcs.merge_into` and the gate command still comes from `gitops.test_cmd`.

## Migration plan

No `orch.toml` change and no action for workspaces. `state.json` keeps its sections. Ticket entries gain one history line per merge (`Merged into <target> at <commit12>`). No new `orch.toml` key, CLI command, hook event, Beads label, metadata key, result-file field, journal line type, notification event or dependency.

**Rollback:** an older orch reads the history line as text, and numbers events by the outbox again.

## Implementation guidance

Tickets follow `openspec/changes/merge-service/tasks.md` (2.1 to 8.1). Modules and signatures:

- `core/merge.py` (new): `MergeKind`, `ApprovalPolicy`, `ConflictHandling`, `AfterEffects`, `MergeSpec`, `MergeResult` as in Decision 2; frozen, compare by value; every `MergeKind` value is a row of `MERGE_KINDS` in the parity test.
- `ports/merge.py` (new): `MergeEffects` as in Decision 3. `ports/vcs.py`: `SyncOutcome`, `Vcs.sync`, `Vcs.head`. `ports/gate_runner.py`: `GateOutcome.why`. `ports/units.py`: `TicketRepository.commit(record: TicketRecord) -> TicketRecord`.
- `adapters/git.py`: `GitVcs.sync` calls `gitops.ensure_base`, `GitVcs.head` calls `gitops._head`, both through the module attribute. `adapters/gate.py` (new): `GitGateRunner`.
- `store/tickets.py`: `StateTickets.commit` puts the record, saves the copy with `state.save_state` and returns the record at the version that save stored.
- `services/merge.py` (new): `MergeService` (Decisions 1, 4, 5); events of a change unit keep version 0. `services/events.py`: `publish` keeps a version above 0, numbers only version 0 by the outbox rule, and logs a repeated key.
- `app/merge.py` (new): `ticket_spec(db, tid, s, target, *, decided, approved) -> MergeSpec`, `change_spec(...) -> MergeSpec`, `GitMergeEffects`, and `merge_ticket(...) -> MergeResult`, `finish_ticket(...) -> bool`, `finish_change(...) -> bool`, which build the service with `GitVcs`, `GitGateRunner`, the Beads tracker, `StateTickets` and `app.events.publish`.
- `gitops.py`: `do_merge` as in Decision 6; `finish_merged` calls `app.merge.finish_ticket`; `_finish_change_merge` calls `app.merge.finish_change` and keeps `change_merge`, `promote_change`, `done` and the branch deletion around it; `_after_merge` is removed and `_publish_merged` moves into the service and `GitMergeEffects`. `kinds.py`: the no-change close commits its record write with `commit` and publishes `UnitClosed` with the saved version. Docstrings in `cli.py`, `beads.py` and `state.py` that name `_after_merge` name the epilogue.
- Error paths: a refused target raises `ValueError` before the spec is built; a pre-merge check, sync conflict, approval mismatch, gate failure or moved target returns today's `MergeResult` kind and text; a failed close logs `could not close the ticket after the merge`, returns False and publishes nothing; a publish error is logged and the merge still returns ok; a repeated outbox key is logged and not published.
- Tests: `tests/unit/test_merge_spec.py`, `tests/unit/test_merge_service.py`, `tests/unit/test_app_merge_specs.py`, `tests/unit/test_merge_service_boundary.py` (new); `tests/unit/test_event_bus.py`, `tests/unit/test_ticket_store.py`, `tests/unit/test_architecture_parity.py`, `tests/integration/test_contract_vcs.py`; `tests/integration/test_merge_service.py` (new) with the fake `bd` and temporary git repos, named `test_req<n>_…`. Tests that patch `_after_merge` or `_publish_merged` patch the service epilogue or `app.events.publish` instead and keep their assertions; outbox keys of ticket events read the saved version. `tests/e2e/test_flow.py` and `tests/e2e/test_release_pipeline_flow.py` pass unchanged.
- Docs in the same change: `docs/architecture.md` (module map rows for the five new modules, the ticket merge path and the epilogue), `docs/architecture-target.md` (B1 done, migration rule 8 limited to units without records), `docs/extending.md` (ticket event versions) and the `changed` fragment `changelog.d/+beads-orch-ycti.changed.md`.
