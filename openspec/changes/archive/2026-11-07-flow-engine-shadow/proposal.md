# Proposal

## Why

- **Step F1 of the approved rework.** The user approved the architecture rework on 2026-11-05 (ADR-0119). ADR-0119 Decision 1 says a unit changes state only by a transition of its kind's state machine, that `flowdef` describes these machines today and that a flow engine will run them (F1–F3). Steps A1, C1, P1, A2, C2, E1, B1, B2 and C3 are done (`docs/architecture-target.md`, 2026-11-06). F1 is candidate `beads-orch-26ha`.
- **Two descriptions of the ticket flow, checked only statically (develop, 2026-11-06).**
  - `flowdef.TICKET` holds 13 nodes and 24 edges with 4 bounds (`max_attempts`, `max_review_rounds`, `max_replans`, `max_sendbacks`). REQ-399 says no code that runs the flow reads it.
  - The code makes these transitions by labels (`awaiting-review`, `ready-to-merge`, `needs-human`), Beads status and record counters, spread over `kinds.py`, `gitops.py` and `loop.py`: 44 top-level functions of these three modules name one of those labels or the counters `attempts`, `review_rounds`, `sendbacks` or `replans` (19 in `kinds.py`, 16 in `gitops.py`, 9 in `loop.py`; AST scan of 2026-11-06).
  - `flowdef.drift()` (REQ-400) checks only that code references resolve and that bound keys and defaults match. Nothing checks that the code takes the edges the definition names. ADR-0119 "Consequences" keeps the static check until F2/F3.
  - The ticket and review records (`TicketRecord`, `ReviewRecord`, ADR-0124) carry no state-machine state; `to_unit()` returns the state `recorded`. Only pipeline runs publish `UnitTransitioned` (REQ-600).
- **F2 (`beads-orch-r28a`) lets the engine drive Ticket and Review.** Before it may do that, the definition and the code have to agree on real work. A shadow run on real transitions shows where they differ, without risk to the flow.

**No saving is claimed.** The shadow adds no process start, `bd` call or git call: it computes from values the calling code already holds. The Workflow follow-up checks this in the `bd-calls` lines.

Candidates: beads-orch-26ha

Coverage: beads-orch-26ha full

## What Changes

- **A flow engine for the ticket level (REQ-648).** `services/flowengine.py` gets `FlowEngine`, standard library only, with no I/O. It is built from a `FlowMachine` (`core/flow.py`) that `app/flowshadow.py` makes from `flowdef.TICKET` and the configured bound values. Its rule table gives each ticket-level edge one outcome and one condition over the unit's counters, the bounds and a few flags. `expect(observation)` returns the edge the definition takes, or none.
- **Every ticket and review transition is shadowed (REQ-649).** At each place where the code moves a ticket from one ticket-level node to another, it calls `app.flowshadow.observe(...)` after it has acted, with the unit, the node it left, what happened (the outcome) and the node it chose. The engine computes its own transition and the shadow compares. The shadow decides nothing: `observe` returns nothing, and an error inside it is caught and logged once. A table `OBSERVED` names the observation site of every ticket-level edge, or marks it as made by a human outside orch.
- **Review units are shadowed at the `review` node (REQ-650).** A review unit is observed when it is created (`start → review`) and when its verdict picks an edge out of `review`. Its reviewed ticket must stand at `review`.
- **Differences are logged, rate-limited, and journaled (REQ-651).** Four kinds of drift: `no-edge` (the definition has no edge between the two nodes), `other-target` (the engine expects another node), `out-of-step` (the unit left a node the shadow did not see it reach) and `no-rule` (no rule or more than one rule fits). Each drift is one journal line of the new type `flow-drift`. The log gets one line per drift signature per dispatcher process, at most 20 signatures, then one line that points to `orch flow drift`.
- **`orch flow drift` reports the differences (REQ-652).** It reads the `flow-drift` journal lines and prints one line per signature with its count, the last unit and the last time, or a JSON document with `--format json`. It is read-only like `orch flow show`.
- **Modified requirement.** flow-show "Today's flow is defined as data at three levels" (REQ-399): the flow engine may read the definition in shadow mode, where it decides nothing.
- **Docs.** ADR-0139, `docs/architecture.md`, `docs/architecture-target.md` (F1 done), the new guide page `docs/guide/how/flow-shadow.md`, `docs/guide/how/flow-graph.md`, `docs/guide/how/run-journal.md`, `docs/reference/cli.md`, the security index and a `feature` fragment.

New:
- CLI command `orch flow drift [--repo DB] [--format text|json]`;
- the journal line type `flow-drift`;
- the feature `flow-shadow` (docs `docs/guide/how/flow-shadow.md, docs/reference/cli.md`), registered in `app/flowshadow.py`; the top-level command `flow` stays with the feature `flow-graph`;
- core: `FlowMachine`, `Observation`, `Drift`, `DriftKind` (`core/flow.py`); service: `FlowEngine` (`services/flowengine.py`); composition: `app/flowshadow.py`.

No new `orch.toml` key, state field, hook event, notification event, Beads label, metadata key, result-file field or dependency. The shadow keeps the last node it saw per unit in memory only; it is empty after a restart.

**The old path.** The shadow replaces no live behaviour: the code still makes every transition, and the engine only computes beside it (migration rule 1, "build the new path beside the old one"). So this change removes no flow code. F2 (`beads-orch-r28a`) switches the ticket flow to the engine and removes the old transition code and the shadow. `flowdef.drift()` stays until F2/F3 (ADR-0119 "Consequences").

Out of scope:
- The engine driving any transition, and removing the ticket flow code (F2, `beads-orch-r28a`).
- The change and pipeline levels and the change-level units (F3, `beads-orch-j1ot`).
- Storing a state-machine state in `TicketRecord` or `ReviewRecord`, or publishing `UnitTransitioned` for tickets (F2).
- `orch graph` and `orch flow show` from the read model (E2, `beads-orch-elp4`).
- Changing `flowdef.TICKET` or the code to fix a drift the shadow finds. Each finding becomes its own ticket (Workflow follow-up).
- A notification or hook event for a drift, and a setting to turn the shadow off.

## Capabilities

### New Capabilities

- `flow-engine`:
  - The flow engine computes ticket-level transitions from the definition (REQ-648).
  - Every ticket and review transition is shadowed and the shadow decides nothing (REQ-649).
  - Review units are shadowed at the review node (REQ-650).
  - Shadow differences are logged, rate-limited, and journaled (REQ-651).
  - `orch flow drift` reports the shadow differences (REQ-652).

### Modified Capabilities

- `flow-show`: "Today's flow is defined as data at three levels" (REQ-399) lets the flow engine read the definition in shadow mode.

## Impact

- **Code:**
  - `core/flow.py` (new): the types.
  - `services/flowengine.py` (new): the rule table and the engine.
  - `app/flowshadow.py` (new): the machine from `flowdef` and `orch.toml`, `observe`, the last-seen memory, the `OBSERVED` table, the rate-limited log, the journal line and the feature registration.
  - `journal.py`: the type `flow-drift` and `append_flow_drift`.
  - `loop.py`, `kinds.py`, `gitops.py`, `cli.py`, `app/merge.py`: one `observe` call per observation site after the code's own action.
  - `cli.py`: `orch flow drift`.
  - `hooks.py`: `beads_orch.app.flowshadow` joins `BUILTIN_FEATURE_MODULES`.
- **Tests:** unit tests for the rules of each ticket-level edge, the `OBSERVED` table against the definition, drift kinds, the rate limit, the journal line and `orch flow drift`; integration tests that a raising engine changes nothing the flow does; one e2e flow with the fake agent through a red gate, changes requested, approval and merge that journals no drift. The existing tests pass unchanged.
- **Invariants:** no push, tag or branch move is added; merges still go only through `merge_into`. No hook event is added, so "hooks never stop the loop" is untouched, and the shadow keeps the same guarantee for itself. The outcomes are fixed names chosen by the code, never text from a ticket or an agent result.
