# Proposal

## Why

- **Step B1 of the approved rework.** The user approved the architecture rework on 2026-11-05 (~08:20 UTC, ADR-0119). ADR-0119 Decision 3 asks for one `MergeService.merge(unit, MergeSpec)` that runs the fixed sequence of every merge kind. Steps A1 (events, ADR-0122), C1 (ticket records, ADR-0124), P1 (Tracker and Vcs ports, ADR-0125) and A2 (event reactions, ADR-0129) are done. This step moves the two ticket merges onto the service (`beads-orch-ycti`); the change merge and the mini change follow in B2 (`beads-orch-ox4y`), the release merges and resolutions in B3 (`beads-orch-un4i`).
- **Code facts (develop, 2026-11-06).**
  - `gitops.py` has 4556 lines. `gitops.do_merge` (lines 2356–2484) runs the ticket merges into the base and into a change branch. Its change-epic branch hands over to `_merge_change` (2689–2764), which repeats the same loop: sync, pin the head, check the approved tip, gate, `merge_into`, retry once when the target moved.
  - The shared epilogue `_after_merge` is called at 3 sites: the ticket merge, the crash recovery `finish_merged` and `_finish_change_merge`.
  - `do_merge` is called at 3 sites in `loop.py` and named in 26 test files (155 lines). `flowdef` names it as the implementation of 4 nodes.
- **The event version is still provisional for tickets.** ADR-0122 Decision 4 numbers a unit's events from the outbox until records exist. C1 kept that rule (ADR-0124 Decision 6): a ticket record's version is unique only within one copy of the state, so two jobs could both publish `#8`, and the outbox would drop the second. ADR-0124 left the switch to the merge service, which runs the merge transition in one place (`beads-orch-qxuxn`).

**No saving is claimed.** The change adds no process start, `bd` call or git call. The merge transition adds one `state.json` save per ticket merge and per no-change close, before the events are published.

Candidates: beads-orch-ycti, beads-orch-qxuxn

Coverage: beads-orch-ycti full
Coverage: beads-orch-qxuxn full

## What Changes

- **One merge service (REQ-620).** `services/merge.py` gets `MergeService.merge(unit, spec)`. It runs the steps in one fixed order:
  1. the pre-merge checks of the spec;
  2. sync the source with its target;
  3. pin the head and check it against the approval;
  4. gate in the spec's scope;
  5. `merge_into` (compare-and-swap), with one retry when the target moved;
  6. the epilogue: after-effects, close, transition, then `UnitMerged` and `UnitClosed`.

  The result keeps today's `(ok, why, kind)` with the same kinds and texts.
- **MergeSpec (REQ-621).** `core/merge.py` gets `MergeSpec`. It holds the merge kind, source, target, gate scope, sync rule, approval policy (the accepted tip and whether a human approved it), conflict handling (retries, the result kind of a moved target) and after-effects (close reason, decision scope, change key). `app/merge.py` builds the two ticket specs, `ticket-into-base` and `ticket-into-change-branch`, from today's rules.
- **The old ticket path is removed (REQ-622).**
  - `gitops.do_merge` keeps its signature and its return value. It hands a change epic to `_merge_change` (B2) and every other ticket to the service.
  - Its ticket body and `_after_merge` are removed.
  - `finish_merged` and `_finish_change_merge` run the service's epilogue.
  - An AST test finds no `merge_into` call for a ticket outside `services/merge.py`, and no second close-and-publish epilogue.
- **Ticket events take the record version (REQ-623, REQ-585 modified).**
  - The epilogue writes the merge transition onto the ticket record (history line `Merged into <target> at <commit12>`) and saves the state. The events carry the version that this save stored.
  - The no-change close of `kinds` saves its record write the same way before it publishes.
  - The bus keeps a positive version a caller gives. The provisional rule of ADR-0122 Decision 4 stays for units without records (changes, runs).
- **Parity matrix (REQ-624).** The rows `ticket-into-base` and `ticket-into-change-branch` of `tests/unit/test_architecture_parity.py` become real checks with in-memory ports. The other six rows stay strict xfails.
- **Docs.** ADR-0133 (amends ADR-0119 Decision 3 on the order of close and events, ADR-0122 Decision 4 and ADR-0124 Decision 6), `docs/architecture.md`, `docs/architecture-target.md` (B1 done, migration rule 8), `docs/extending.md` (event versions) and a `changed` fragment.

New:
- core: `MergeSpec`, `MergeKind`, `MergeResult` (`core/merge.py`);
- ports: `MergeEffects` (`ports/merge.py`), `Vcs.sync` and `Vcs.head`, `GateOutcome.why`, `TicketRepository.commit`;
- service: `MergeService` (`services/merge.py`); adapter: `GitGateRunner` (`adapters/gate.py`); composition: `app/merge.py`;
- state: the ticket history line `Merged into <target> at <commit12>`, written once per ticket merge. No new section or field.

No new `orch.toml` key, CLI command, hook event, Beads label, metadata key, result-file field, journal line type, notification event or dependency. No user-visible mechanism is added or changed, so no guide page or feature registration changes (proposer rule 7).

Out of scope:
- The change merge's own sequence (`_merge_change`) and the mini change (B2, `beads-orch-ox4y`). Only their epilogue moves, so that one epilogue remains.
- The release merges, the merge-back, the bug batch and the resolution flow with its own recovery (B3, `beads-orch-un4i`). A resolution ticket's own merge into its change branch already runs through `do_merge`, so it moves with the ticket path. Its parity row stays an xfail until B3 moves the resolution flow.
- The hold decision before the merge queue (`merge_or_hold`, `hold_for_approval`). The service checks the head against the approved or decided tip, as `do_merge` does today. The read model's equality test (E1) keeps the two decisions together.
- Event versions of change and run units, which keep the provisional rule until their records give a saved version (C2/C3 and later).

## Capabilities

### New Capabilities

- `merge-service`:
  - One merge service runs the ticket merges in a fixed order (REQ-620).
  - A MergeSpec describes each ticket merge kind (REQ-621).
  - The old ticket merge path is removed and one epilogue remains (REQ-622).
  - Ticket events carry the saved ticket record version (REQ-623).
  - The parity matrix checks the ticket merge kinds (REQ-624).

### Modified Capabilities

- `domain-events`: REQ-585 (merges, no-change closes and archives emit domain events). The scenarios "Ticket merge" and "Second merge of a reopened ticket" now name the saved record version instead of `#1` and `#2`.

## Impact

- **Code:**
  - `core/merge.py` (new): the spec and result types.
  - `ports/merge.py` (new), `ports/vcs.py`, `ports/gate_runner.py`, `ports/units.py`: the port additions.
  - `services/merge.py` (new): the sequence and the epilogue.
  - `services/events.py`: a positive version is kept.
  - `adapters/git.py`: `sync` and `head`. `adapters/gate.py` (new) wraps `gitops._gate_of`.
  - `store/tickets.py`: `commit`.
  - `app/merge.py` (new): the specs, the `MergeEffects` implementation and the service wiring.
  - `gitops.py`: `do_merge` hands over; the ticket body and `_after_merge` are removed; `finish_merged` and `_finish_change_merge` call the epilogue.
  - `kinds.py`: the no-change close commits its record write before it publishes.
- **Tests:** unit tests for the service with in-memory ports (order, retry, approval, failed close, event version), the spec builders, the bus version rule, the AST guard and the parity rows. The existing integration and e2e merge tests keep their assertions. Where a test asserts `#1` or `#2` in an outbox key, it now reads the saved record version.
- **Invariants:** branches still move only by `GitVcs.merge_into`, which the service reaches through the Vcs port. No push, tag or new subprocess is added. A failing publish or subscriber is caught and logged, so it never stops the loop.
