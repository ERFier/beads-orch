# Proposal

## Why

- **Step F2 of the approved rework.** The user approved the architecture rework on 2026-11-05 (ADR-0119). ADR-0119 Decision 1 says a unit changes state only by a transition of its kind's state machine. F1 (`beads-orch-26ha`, ADR-0139, archived 2026-11-07, released in v0.57.0 on 2026-11-07) runs the ticket machine of `flowdef` beside the code in shadow mode. ADR-0139 "Migration" leaves to F2 (`beads-orch-r28a`): the engine drives, the observation calls and the shadow go, and the review shadow becomes a Review state machine.
- **The code still decides every transition (develop `344dbc62`, 2026-11-07).**
  - 21 `flowshadow.observe` calls sit after the code's own decision: 12 in `kinds.py`, 5 in `gitops.py`, 2 in `loop.py`, 1 in `cli.py`, 1 in `app/merge.py`.
  - The four bounds are compared in 6 places outside the engine: `kinds._fail` (attempts), `kinds.escalate` (replans), `kinds._process_review` (review rounds twice, review attempts once) and `gitops.send_back` (send-backs). Each place has its own arithmetic: a red attempt and a review round count before the check, a send-back after it.
  - 42 lines of `kinds.py`, `gitops.py`, `loop.py`, `cli.py` and `app/merge.py` name the labels `awaiting-review`, `ready-to-merge` or `needs-human`.
  - `TicketRecord` and `ReviewRecord` store no state-machine state; `to_unit()` returns `recorded`. Tickets publish no `UnitTransitioned`.
- **The definition lacks transitions the code makes.** Bug `beads-orch-hudns` (2026-11-07, found while observing the work path, not in this batch) names two: a retried ticket is dispatched again from `implement`, and an attempt that fails before the gate (no result file, unresolved base merge) has no edge. Reading the code finds more, for example a ticket closed without review because it changed nothing, an escalation to another implementer role, and a ticket that waits for an answer (design Decision 4). An engine that drives must know all of them.
- **Two checks for one fact.** `flowdef.drift()` (REQ-400) checks that the ticket level's code references resolve and that the bound keys are read somewhere. Once the engine runs the definition, those references and bound reads are the engine's own tables, which it checks when it is built.

**No saving is claimed.** The engine adds no `bd` or git call. Each transition adds one record write and one outbox entry to the `state.json` save that the code makes today at that point. The Workflow follow-up compares the `bd-calls` lines and the pass time with the week before.

Candidates: beads-orch-r28a

Coverage: beads-orch-r28a full

## What Changes

- **Records carry their node (REQ-662).** `TicketRecord` and `ReviewRecord` get the field `node`, the state-machine state. A record without it gets its node from its labels, status and pending review once, when it is read. `to_unit()` returns the node instead of `recorded`. Every transition publishes `UnitTransitioned` with the node it left and the node it reached.
- **The engine makes every transition (REQ-663, REQ-648 modified).** Ticket work, review processing, approval and merge report an outcome and call `app.ticketflow.fire`. The engine takes the record's node, the outcome, the counters, the bounds and flags. It picks the edge and counts or resets the counters. The edge's effect runs next: labels, status, the review ticket, the hold, the merge queue. Only then is the record saved at the new node, so a failing effect leaves the unit where today's code would. These effects are today's code from `kinds` and `gitops`, registered per edge. The bound checks of `kinds` and `gitops` are removed, and the labels `awaiting-review`, `ready-to-merge` and `needs-human` change only in effects and holds.
- **The definition covers what the code does (REQ-663).** `flowdef.TICKET` gets eight edges (design Decision 4): failures before the gate count as failed attempts, a run that cannot start stops for a human, deferred questions routed to a replan, a close without review when nothing changed, and the escalations to another role or to a replan after review rounds. A new bound `escalations` (no `orch.toml` key, the number of configured roles) bounds the escalation edges. Work that ends without an outcome (no worktree, provider unavailable, an awaited answer) leaves the unit at its node.
- **Review units run their own level (REQ-664).** A new level `review` is the sub-level of the ticket node `review`: start, run, needs-human, and the ends approved, changes-requested and closed. A review unit is `review:<db>:<rid>`, keyed by the review ticket, which now has its own node. When a review unit reaches an end, it fires the verdict edge of its reviewed ticket. `orch flow show` prints four levels (REQ-399, REQ-401 and REQ-405 modified).
- **A refused transition holds the unit (REQ-665).** An outcome with no edge, or with more than one, from the stored node gets no guess. The unit stays at its node, is held for a human with the reason `flow: no edge for <outcome> at <node>`, and the refusal is written as a `flow-drift` journal line of kind `no-rule`.
- **`orch flow drift` reports refused transitions (REQ-652 modified and renamed).** Same command, options, formats and exit codes. It now reports the engine's refusals, and still groups older shadow lines.
- **Status views place a ticket at its stored node (REQ-666).** The read model's flow step for a ticket or review with a record is that record's node. Labels are used only for rows without a record. `orch graph` draws the same machine that runs.
- **`orch approve` stores the approval only.** The merge queue fires `human-approved` when it finds the stored approval of a unit at `human-approval`, so the CLI writes no record and publishes no event.
- **The old paths are removed.** This means `app.flowshadow.observe`, `OBSERVED`, the last-seen memory, the 21 observation calls, `kinds._counts`, the 6 bound checks in `kinds` and `gitops`, and the ticket and review parts of `flowdef.drift()` (REQ-400 modified). REQ-649, REQ-650 and REQ-651 are removed.
- **Feature.** The feature `flow-shadow` becomes `flow-engine`. Its guide page `docs/guide/how/flow-shadow.md` becomes `docs/guide/how/flow-engine.md`.
- **Docs.** ADR-0144, `docs/architecture.md` (module map and the generated flow diagrams, now four), `docs/architecture-target.md` (F2 done), `docs/guide/how/flow-engine.md`, `docs/guide/how/flow-graph.md`, `docs/reference/cli.md`, the security index, and a `changed` fragment.

New:
- state: the field `node` in each ticket and review entry and the counter `escalations` in each ticket entry of `state.json` (an older orch keeps them as unknown keys);
- the `orch flow show --level` value `review`;
- the flow level `review`, the new ticket edges and the bound `escalations` in the `orch-flow` document (`"v": 1` stays: REQ-401 allows new values);
- core: `FlowState`, `Transition`, `Refusal` (`core/flow.py`); service: `FlowEngine.fire` (`services/flowengine.py`); composition: `app/ticketflow.py` (`fire`, the effect registry);
- the feature `flow-engine` (it replaces `flow-shadow`).

**Visible differences.**
- `orch flow show`, its BPMN and `orch graph` show the `review` level and the new edges, and place tickets and reviews at their stored node.
- A ticket whose `escalate_to` chain is cyclic stops at `needs-human` after as many escalations as there are roles; today it escalates without end.
- A transition the definition lacks holds the unit for a human with a `flow:` reason instead of being made.

No new `orch.toml` key, CLI command or option, hook event, notification event, Beads label, metadata key, result-file field, journal line type or dependency.

Removed: `app/flowshadow.py` (its report functions move to `app/ticketflow.py`), the feature name `flow-shadow`, and the drift kinds `no-edge`, `other-target` and `out-of-step` as new journal lines (old lines are still reported).

Out of scope:
- The change and pipeline levels, and the role kinds `plan`, `replan`, `answer`, `rank`, `delegate` and `summary` (F3 `beads-orch-j1ot`, and their own units). A ticket enters the ticket machine through a `work` role, and a review unit through a `review` role.
- Selection and dispatch order, admission and the merge queue. The loop still picks the same tickets in the same order. The engine records the transition and does not schedule.
- Question routing (`services/questions.py`, ADR-0136) still decides whether deferred questions go to a replan. The ticket only reports the outcome.
- Bug `beads-orch-hudns` is not in this batch. Its two transitions are part of design Decision 4, and the shadow it reports on is removed here. Closing it is left to the ranking.
- `orch flow show` and `orch graph` options, and the `orch-flow` schema version.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `flow-engine`:
  - ADDED "Ticket and review records carry their flow node" (REQ-662), "The engine makes every ticket and review transition" (REQ-663), "Review units run the review level" (REQ-664), "A refused transition holds the unit" (REQ-665), "Status views place units at their stored node" (REQ-666);
  - MODIFIED REQ-648 (the engine decides and counts);
  - RENAMED and MODIFIED REQ-652 ("orch flow drift reports refused transitions");
  - REMOVED REQ-649, REQ-650, REQ-651 (the shadow).
- `flow-show`: RENAMED and MODIFIED REQ-399 ("Today's flow is defined as data at four levels"; the engine runs the ticket and review levels); MODIFIED REQ-400 (no ticket or review checks in `drift()`), REQ-401 (four levels in the JSON scenario) and REQ-405 (the `review` level and heading).

## Impact

- **Precondition.** This change builds on F1 (ADR-0139), C1 (ADR-0124) and A1 (ADR-0122), all on develop. In the pinned order of `docs/architecture-target.md`, it follows B3 (`merge-service-rest`) and E2 (`read-model-graph`), both in flight. The merge observation sits where B3 leaves the ticket merge epilogue, and REQ-666 changes the step rule that E2 moves into `services/flowview.py`.
- **Code:**
  - `core/flow.py`, `services/flowengine.py`: the state, the counter changes, `fire`;
  - `app/ticketflow.py` (new): `fire`, the effect registry, the refusal hold and the drift report;
  - `app/flowshadow.py` removed;
  - `flowdef.py`: the review level, the new edges, the bound `escalations`, `drift()` without the ticket and review checks;
  - `core/units.py`, `store/tickets.py`: `node`, the derived node, `to_unit()`;
  - `kinds.py`, `gitops.py`, `loop.py`, `cli.py`, `app/merge.py`: outcomes and `fire` in place of decisions, observations and label changes;
  - `services/flowview.py` (from E2): the step from the record;
  - `flowrender.py`: four levels;
  - `hooks.py`: `beads_orch.app.ticketflow` replaces `beads_orch.app.flowshadow` in `BUILTIN_FEATURE_MODULES`.
- **Tests:**
  - unit: the rules, counters and refusals of both levels; the effect table against the definition; the node migration; `orch flow drift`;
  - integration: the work, review, approval, send-back and merge paths with the fake `bd` and temporary git repos;
  - e2e: the existing flows unchanged in what they check, plus one bound parity flow.
  - The shadow tests are removed with the shadow; their scenarios become engine scenarios.
- **Invariants:** no push, tag or branch move is added. Merges still go only through `merge_into`. No hook event is added. Outcomes and flags are fixed names chosen by the code, never text from a ticket or an agent result.
