# Design

## Context

ADR-0119 Decision 3 puts every merge behind `services.merge.MergeService.merge(unit, MergeSpec)`. The layer rules of `docs/architecture-target.md` apply:
- a service imports only `core`, `ports` and `services`, and starts no process and touches no file;
- `store` and `adapters` may wrap legacy modules;
- `app` is the composition root, and only legacy modules (`loop`, `cli`, `gitops`, `kinds`) import it.

Today `gitops.do_merge(db, tid, s, target=None, *, decided=None, approved=False)` does the following for a ticket that is not a change epic:
1. It refuses a target that `movable` rejects (`ValueError`).
2. It runs the pre-merge checks, each returning a kind:
   - open sub-tickets (`children`);
   - a held change (`change`);
   - the base sync of the ticket's change branch (`change`/`moved`);
   - the active proposal's folder and coverage (`proposal`);
   - the decision record (`env`).
3. It runs at most two attempts. Each attempt:
   - runs `ensure_base` (`conflict`);
   - pins the head;
   - checks the pinned head against the accepted tip (`moved`/`approval-moved`);
   - gates with `_gate_of` in scope `full` or `integration` (`gate`/`env`);
   - checks that the branch did not move meanwhile (`moved`);
   - calls `vcs(db).merge_into`. A target that moved during the gate is journalled as `gate_discarded` and retried once, then returns `moved`.
4. On success it runs `_after_merge`:
   - registers the decision and drops the labels `ready-to-merge` and `needs-human`;
   - closes the ticket (a failure is logged and returns False);
   - logs `merged into` and publishes `UnitMerged` and `UnitClosed` (plus `ChangeArchived` for an archive ticket).
5. Then it finishes a replan (`_finish_replan`) and removes the worktree.

`finish_merged` (crash recovery) and `_finish_change_merge` call the same `_after_merge`.

Events of every unit are numbered by the outbox: one more than the highest stored version of the unit (ADR-0122 Decision 4). Ticket records have versions since C1, but ADR-0124 Decision 6 kept the outbox rule:
- every job saves its own copy of the state;
- `save_state` merges a record's `version` by advances (`disk + mine - base`);
- so two copies can hold the same in-memory version.

Tests monkeypatch `gitops` attributes (`ensure_base`, `_gate_of`, `vcs`, `bd_close`, `issue`, …) and call `gitops.do_merge` directly (26 files).

## Goals / Non-Goals

**Goals:**
- One service runs the ticket merges into the base and into a change branch, in the fixed order of ADR-0119 Decision 3, with today's results and texts.
- `MergeSpec` describes these two kinds as data. B2 and B3 add their kinds as specs, not as new sequences.
- The ticket body of `do_merge` and `_after_merge` are removed. One epilogue remains for every caller.
- Ticket events carry a ticket record version that no other copy of the state can store (`beads-orch-qxuxn`).

**Non-Goals:**
- the change merge's sequence and the mini change (B2);
- release merges, merge-back, bug batches and the resolution flow (B3);
- the hold decision before the merge queue (`merge_or_hold`);
- event versions of change and run units;
- moving `gitops` functions into other modules. Adapters call them through the module attribute.

## Decisions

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

A step that today returns early returns the same kind and text from the service. The order inside an attempt is today's order. The steps of ADR-0119 Decision 3 map like this:
- sync → `vcs.sync`;
- gate scope → `spec.gate_scope`;
- gate → `gate.run`;
- approval → the pinned-head check against `spec.approval`;
- `merge_into` → `vcs.merge_into`;
- emit, transition, close → `finish`.

Rejected:
- A class per merge kind with overridden steps. Each kind would grow its own sequence again, which is the drift ADR-0119 removes.
- Moving the pre-merge checks into the service. They read the proposal, the change records and Beads children. Those are legacy reads that a service may not import, so they stay behind the `MergeEffects` port.

### Decision 2: MergeSpec and the two ticket specs

`core/merge.py` holds only frozen dataclasses and enums:

- `MergeKind(StrEnum)`: the eight names of the parity matrix. Only `ticket-into-base` and `ticket-into-change-branch` are built in this step.
- `ApprovalPolicy`: `accepted: frozenset[str] | None` (the decided or approved tip; `None` means any head) and `approved: bool` (a human approval; a moved head gives `approval-moved`, otherwise `moved`).
- `ConflictHandling`: `retries: int` (1) and `moved_kind: str` (`moved`).
- `AfterEffects`: `close_reason`, `decision_scope` (`base` or `change:<name>`), `change_key` (or empty), `change_merge: bool`, `what` (the log prefix) and `finish_replan: bool`.
- `MergeSpec`: `kind`, `db`, `source` (branch), `target`, `checkout` (the worktree path or `None` for a detached one), `gate_scope` (`full` or `integration`), `sync` (`base` = bring the target into the source checkout, refuse a dirty one; `none`), `approval`, `conflict` and `after`.

`app/merge.py` builds the ticket specs with today's rules:
- `ticket_base` gives the target, `_worktree_of` the checkout and branch;
- the scope is `integration` for a change member whose target is not the base, otherwise `full`;
- the decision scope is `change:<name>` for such a member;
- `decided` and `approved` become the approval policy.

The refusal of a target that `movable` rejects stays a `ValueError` raised before the spec is built.

Rejected: callables inside `MergeSpec` for the per-kind effects. The spec would stop being data. Tests could no longer compare specs, and the parity probe could not build them without the legacy modules.

### Decision 3: Ports for the legacy steps

The service reaches the outside world only through ports:

- `Vcs`, two methods added:
  - `sync(checkout, target) -> SyncOutcome(state, paths)` wraps `gitops.ensure_base`;
  - `head(rev, at=None)`.
  
  `merge_into` is unchanged. It stays the only branch mover (ADR-0019, ADR-0125).
- `GateRunner`: `GateOutcome` gains `why` (today's failure text). `failure` carries `env` or `code`. `adapters/gate.py` `GitGateRunner` wraps `gitops._gate_of` with `merge=True` and `changed_base=refs/heads/<target>`. The request carries the pass state as an opaque context object held by the adapter, not by the service.
- `Tracker.close`, `Tracker.remove_label`: unchanged.
- `TicketRepository.commit` (Decision 5).
- `MergeEffects` (new, `ports/merge.py`), implemented in `app/merge.py` over `gitops`:
  - `check(spec) -> MergeResult | None`: the pre-merge checks in today's order;
  - `discarded(spec, commit, reason)`: the `gate_discarded` journal line;
  - `before_close(spec)`: register the decision and run the kind's own effect, for example the test budget of a change merge;
  - `after_close(spec)`: finish a replan and remove the worktree;
  - `extra_events(spec, commit) -> tuple[Event, ...]`: `ChangeArchived` for an archive ticket.

The adapters call `gitops` functions through the module attribute at call time (`gitops._gate_of(...)`, not a name bound at import). So the existing monkeypatches of the tests keep working.

Rejected: passing `gitops` functions into the service as plain callables. That gives the service an untyped legacy surface that no contract test or fake can follow.

### Decision 4: One epilogue, in today's observable order

`finish(unit, spec, commit)` does the following:
1. `effects.before_close`, then drop `ready-to-merge` and `needs-human`;
2. `tracker.close(reason)`. On failure it logs `could not close the ticket after the merge` and returns False, and nothing is published;
3. log `<tid>: <what>merged into <db>/<target>`;
4. the transition (Decision 5);
5. publish `UnitMerged`, `UnitClosed` (outcome `merged`) and `effects.extra_events`;
6. `effects.after_close`.

A publish error is caught and logged as today.

ADR-0119 Decision 3 lists "emit `UnitMerged`, transition, close". This order would publish for a ticket whose close failed (REQ-585 "Failed close") and would call the `merged` hook before the close. ADR-0133 amends Decision 3 to close, transition, emit.

`gitops.finish_merged` (recovery) calls `finish` with the ticket spec and the target's tip. `_finish_change_merge` calls `finish` with a change spec built in `app/merge.py`. The change spec has kind `change-merge`, `change_merge=True` and the test budget as its `before_close`. The change merge's own sequence stays in `_merge_change` until B2. This keeps one epilogue, as migration rule 1 requires.

Rejected: keeping `_after_merge` for the change merge until B2. There would be two live epilogues that must publish the same events.

### Decision 5: Ticket events take the saved record version

The transition is one ticket record write:
- the merge: `noted("Merged into <target> at <commit12>")`;
- the no-change close of `kinds`: the write it already makes (the history line `No change over <base>`).

`TicketRepository.commit(record) -> TicketRecord` puts the record and saves the pass's copy of the state with `save_state`. It returns the record with the `version` that this save stored. The events of the transition carry that version.

The saved version is unique:
- saves run one at a time under the state lock;
- a save that contains an advance of the entry stores `disk + (mine - base) > disk`;
- so the stored version of an entry grows strictly with every save that writes it, and no two transitions save the same version.

In-memory versions of other copies are never used for events.

`EventBus.publish` keeps a version above 0 that the caller sets. For version 0 it applies ADR-0122 Decision 4. Ticket events always carry a saved version. Change and run events keep 0 until their records give a saved version.

Rejected:
- The in-memory record version (ADR-0124 Decision 6: two jobs can hold the same version).
- Reading the disk version at publish time without a save. The version would not match any stored record write, and a later save could store it again.
- The record version only for merge events, with the no-change close kept on the outbox rule. Both publish `UnitClosed` of the same ticket, so the two numberings could collide.

### Decision 6: `do_merge` stays as the entry point

`gitops.do_merge` keeps its signature, return value and docstring contract. Its body becomes:
- `ValueError` for a target that may not move;
- the change-epic branch (`_merge_change`, B2);
- otherwise `app.merge.merge_ticket(db, tid, s, target, decided=..., approved=...)`.

The 3 `loop.py` call sites, the 4 `flowdef` nodes and the tests keep calling `do_merge`.

Rejected: switching the callers to `app.merge` now. `gitops` would stay the change-merge entry point anyway (B2), and 26 test files would change for no behavioural gain.

### Decision 7: The parity rows and the boundary guard

- `tests/unit/test_architecture_parity.py`: `merge_events(kind)` builds the service with in-memory fakes of the six ports for the two ticket kinds and returns the `UnitMerged` events it published. Their two rows lose the xfail marker. The other kinds still raise `NotImplementedError`, and their rows stay strict xfails (one marker per parameter).
- `tests/unit/test_merge_service_boundary.py` (new) scans `src/beads_orch` with `ast`:
  - `merge_into` is called only in `services/merge.py` and in the paths of B2 and B3 (`gitops._merge_change`, `pipeline.py`, listed by name with their step);
  - `bd_close` and `tracker.close` with a `Merged into` reason are called only in `services/merge.py`;
  - `_after_merge` does not exist.

Rejected: no guard. Rule 1 (no second live path) would then rest on review alone.

### Invariants

- **Branch moves.** Only `GitVcs.merge_into` moves a target, now reached through the Vcs port. No new branch move, push or tag is added.
- **Hooks never stop the loop.** The epilogue catches publish errors, and subscribers stay behind the bus (ADR-0122 Decision 5).
- **No push.** Unchanged. `push_review_branch` is not on this path.
- **Untrusted data.** No ticket text becomes a command. The gate command still comes from `gitops.test_cmd` inside the adapter.

## Risks / Trade-offs

- **[Monkeypatched names]** → Mitigation: the adapters call `gitops` through the module attribute, and the existing tests run unchanged in what they check.
- **[One more save per merge]** → the state is saved once more per ticket merge and no-change close, under the state lock. This is accepted as small next to the gate. The Workflow follow-up measures pass time.
- **[Old outbox entries]** → an entry stored under the outbox rule before the upgrade (for example `UnitClosed@ticket:r:t#2`) could share a key with a saved version of the same ticket. This only applies within 7 days after the upgrade (REQ-586 prune), only for a ticket with a pending or recent entry, and only when the saved version equals that number. The outbox then stores nothing (REQ-581), as today for any repeated key. The bus logs `events: <key> already stored; not published again`, so the case is visible.
- **[A spec that is too wide]** → B2 and B3 may add fields. `MergeSpec` is internal, so it is not a compatibility surface.

## Migration Plan

No `orch.toml` change and no action for workspaces. `state.json` keeps its sections. Ticket entries gain one history line per merge. Rollback: an older orch reads the history line as text, and numbers events by the outbox again.

## Open Questions

None.
