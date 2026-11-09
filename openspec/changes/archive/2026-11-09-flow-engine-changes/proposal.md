# Proposal

## Why

- **Step F3 of the approved rework.** The user approved the architecture rework on 2026-11-05 (ADR-0119). `docs/architecture-target.md` pins F3 (`beads-orch-j1ot`): the engine drives the change-level units. F2 (`beads-orch-r28a`, ADR-0144, merged 2026-11-08) lets the engine drive tickets and reviews and leaves the change level to F3 (ADR-0144 "Migration", inventory rows G-6, G-13 and A-2). ADR-0131 Decision 3 left checked change-level transitions and a stored state to F3.
- **The code still decides every change-level transition (develop `72d01302`, 2026-11-09).**
  - 18 calls of the record transitions of `core/units.py` sit at their decision sites: 6 in `specs.py`, 7 in `gitops.py`, 4 in `app/merge.py` and 1 in `app/admission.py`. Two more `gitops._put` calls write `blocked` directly.
  - `specs.sync_specs` decides per pass and per record whether a change waits, files its archive ticket, finishes (`specs._finish`) or starts its change merge (`app.merge.change_ready`, which replaced `gitops._change_merge` in B2).
  - The mini change is finished in two places: `gitops.finish_closed_replans` and `GitMergeEffects.after_close`.
  - `process_archive` (`archive.py`) runs the archive CLI, the checks, the link rewrite of `beads-orch-u634` and the validation in one function, then hands the archive ticket to `merge_or_hold`.
  - A change-level record stores no node. Its `to_unit()` returns a state derived from its fields (REQ-609). Change-level units publish no `UnitTransitioned`.
- **Two descriptions of one flow.** `flowdef.CHANGE` names `decisions` and `change-merge → done` "into integration branch". The code knows no decision step, and the change merge moves the base branch. `flowdef.drift()` (REQ-400) still checks the change level's code references, which F2 left for F3.
- **The archive priority already comes from the change.** A3 (`beads-orch-ajoz`, ADR-0145) creates the archive ticket with `first_priority(ARCHIVE, merge_parent(...))`. This change moves that call into the archive filing effect unchanged.

**No saving is claimed.** The engine adds no `bd` or git call. Each transition adds one record write and one outbox entry to the `state.json` save the code makes at that point today. The Workflow follow-up compares the `bd-calls` lines and the pass time with the week before.

Candidates: beads-orch-j1ot

Coverage: beads-orch-j1ot full

## What Changes

- **Change-level records carry their node (REQ-687).** `ChangeRecord`, `BugBatchRecord` and `MiniChangeRecord` get the field `node`, a node of the change level. `ArchiveRecord` gets `node`, a node of the new level `archive`. A record without it gets a node derived once from its fields. `to_unit()` returns the node. Every transition publishes `UnitTransitioned`.
- **The engine makes every change-level transition (REQ-688, REQ-648 modified).**
  - The code reports an outcome and calls `app.changeflow.fire`. The engine picks the edge from the stored node, and the edge's effect runs before the save.
  - `specs.sync_specs` keeps its pass but only reports: `plan-closed`, `tickets-done` and `archived`.
  - `specs._finish` (close the epic, `UnitClosed` `finished`), `app.merge.change_ready` (start the change merge) and the archive filing become effects. So do the mini change's finish and the change merge's finish.
  - A Change enters at `plan`, a BugBatch and a MiniChange at `tickets`. The proposal nodes stay the pipeline run's.
- **Archive units run their own level (REQ-689).** The level `archive` is the sub-level of the change node `archive`: `start`, `run`, `merge`, `needs-human` and the ends `archived` and `closed`.
  - `process_archive` reports `dispatched`, `archived`, `archive-failed` and `cannot-run`.
  - The link rewrite of `beads-orch-u634` is the effect of `run>merge:archived`, with the commit and the hand-over to the merge. A failed rewrite still holds with today's text.
  - The archive ticket's approval, merge and send-backs stay on the ticket level (F2).
- **The definition follows the code (REQ-399 and REQ-400 modified).**
  - `flowdef.CHANGE` drops `decisions`: decision tickets are tickets of `tickets`.
  - It gets `plan>tickets:planned`, the three ends of `tickets` and the mini change's two ends.
  - `change-merge>done` becomes `into base`.
  - `drift()` no longer checks the change level.
- **Refusals (REQ-665 and REQ-652 modified).** A refused change-level transition keeps the node, holds the change's epic with `flow: no edge for <outcome> at <node>` and writes a `no-rule` line. `orch flow drift` names the unit kinds `change`, `bug-batch`, `mini-change` and `archive`.
- **Status views (REQ-690).** `orch graph` gives a change-level unit with a record the step of its stored node. Rows without a record keep REQ-432.
- **Old paths removed.** These are the decisions in `sync_specs`, the inline finishes in `gitops.finish_closed_replans` and `GitMergeEffects`, the direct `_finish`/`change_ready` calls, and the change level in `flowdef.drift()`. A unit test finds no change-level record transition outside an effect, a hold or a stay.
- **Docs.** ADR-0161, `docs/architecture.md` (module map, five generated flow blocks), `docs/architecture-target.md` (F3 done), `docs/guide/how/flow-engine.md`, `docs/reference/cli.md`, the security index and a `changed` fragment.

New:
- state: the field `node` in each `specs` entry and in its archive part (an older orch keeps it as an unknown key);
- the `orch flow show --level` value `archive`, and the level `archive` in the `orch-flow` document (`"v": 1` stays);
- outcomes `plan-closed`, `replan-requested`, `tickets-done`, `archived`, `archive-failed`, `epic-closed`; flag `openspec`;
- composition: `app/changeflow.py` (`fire`, the effect registry of the change and archive levels).

**Visible differences.**
- `orch flow show`, its BPMN and `orch graph` show the `archive` level and the changed change level.
- The archive validation runs before the link rewrite. A folder that fails both reports the validation.
- A change-level transition the definition lacks holds the change's epic with a `flow:` reason.

No new `orch.toml` key, CLI command, hook event, notification event, Beads label, metadata key, result-file field, journal line type or dependency. The feature `flow-engine` stays; its summary and guide page now name the change level.

Out of scope:
- **The pipeline level and the role kinds `plan`, `answer`, `rank`, `delegate` and `summary`.** Pipeline runs keep their run states (C3). The candidate names the change-level units.
- **The Resolution's own states.** A base conflict and a `blocked` change stay holds at the change's node, with today's Resolution sub-record. They are not transitions.
- **The archive ticket's ticket-level path.** Its approval, merge queue and send-back stay as F2 made them. Admission, the merge queue order and the change merge's merge service spec are unchanged.
- No new `orch.toml` key, label or bound, and no `orch-flow` schema version.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `flow-engine`:
  - ADDED "Change-level records carry their flow node" (REQ-687), "The engine makes every change-level transition" (REQ-688), "Archive units run the archive level" (REQ-689), "Status views place change-level units at their stored node" (REQ-690);
  - MODIFIED REQ-648 (all four engine-run levels), REQ-652 (change-level unit kinds) and REQ-665 (a refused change-level unit holds its epic).
- `flow-show`: RENAMED and MODIFIED REQ-399 ("Today's flow is defined as data at five levels"), MODIFIED REQ-400 (no change-level checks), REQ-401 (five levels) and REQ-405 (`--level archive`).
- `unit-records`: MODIFIED REQ-609 (the unit state is the stored node) and REQ-611 (the store writes `node`).

## Impact

- **Precondition.** F2 (ADR-0144) and A3 (ADR-0145) are on develop. F3 is the last step of the pinned order.
- **Code:**
  - `services/flowengine.py`: the rules of the change and archive levels; `core/flow.py` unchanged;
  - `app/changeflow.py` (new): `fire`, `EFFECTS`, the refusal hold of an epic;
  - `app/ticketflow.py`: the engine cache, the signature limit and the drift report shared with it;
  - `flowdef.py`: the change level, the level `archive`, `drift()` without the change level;
  - `core/units.py`, `store/changes.py`: `node`, derived nodes, `to_unit()`;
  - `specs.py`, `archive.py`, `gitops.py`, `app/merge.py`: outcomes and `fire` in place of decisions, effects registered; `candidates.py` and `gitops.open_replan_change`: new records at `tickets`;
  - `cli.py`: `orch flow show --level archive`;
  - `services/flowview.py`, `app/readmodel.py`: the stored node as the step;
  - `flowrender.py`: five levels.
- **Tests:**
  - unit: the rules, the effect table, the node derivation, the transition scan;
  - integration: plan, finish, archive, change merge, bug batch and mini change paths with the fake `bd` and temporary git repos;
  - e2e: the existing change flows unchanged in what they check, plus one flow that asserts the change and archive transition sequence.
- **Invariants.** No push, tag or branch move is added. The change merge still moves the base only through `merge_into` inside the merge service. No hook event is added. Outcomes and flags are fixed names chosen by the code.
