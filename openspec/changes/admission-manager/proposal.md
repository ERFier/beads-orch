# Proposal

## Why

- **Step D1 of the approved rework.** The user approved the architecture rework on 2026-11-05 (ADR-0119). ADR-0119 Decision 5 asks for one admission manager that decides whether a unit may start. Steps A1, C1, P1, A2, C2, E1, B1 and C3 are done. The parity row "every unit kind counts in admission" in `tests/unit/test_architecture_parity.py` is still a strict xfail that names this candidate (`beads-orch-uyhw`).
- **The work limits live in five places (develop, 2026-11-06).**
  - `loop.dispatch_order` reads `wip_limit` and computes the WIP room in its inner `free()`. `loop.order_ready` and `app/readmodel.build` read `wip_limit` again (3 reads in all).
  - `flow.wip_count` counts the reviews, queued merges, the merging ticket and the running new work.
  - `slots.py` (339 lines) counts the change slots and decides `may_plan` and `grant`. `pipeline.py` reads `max_changes` at 3 sites (`_early_start`, `_propose_gate`, `_slot_wait`), and `candidates._apply_bug_batch` and `loop.dispatchable` read the slot count again.
  - `pool.Admission._reason` decides `max_gates`, the gate CPU share, the tool limit, memory and CPU.
  - Provider pauses, `orch pause --all` and the schedule holds (`tickets`, `merges`, `pipeline`) are checked inline in `loop.run`, `loop.dispatchable` and `cli`.
  - 25 test files name `wip_count`, `slots.may_plan`, `slots.grant`, `Admission` or `_reason`.
- **No way to finish work without starting new work.** User need of 2026-11-05: before an upgrade or a break, the operator wants orch to finish what it started and start nothing new. Today only `orch pause --all` exists (ADR-0030). It also holds reviews, rework and every other agent run, so started work stops half done.

**No saving is claimed.** The change adds no process start, `bd` call or git call. Facts that cost a `bd` read stay lazy, as today: the WIP count reads the open tickets only when a new ticket asks for room.

Candidates: beads-orch-uyhw

Coverage: beads-orch-uyhw full

## What Changes

- **One admission manager (REQ-642).** `services/admission.py` gets `AdmissionManager`. It holds every work-limit rule and nothing else:
  - `hold(work, facts)`: the pass-wide holds of `orch pause --all` and the schedule (`tickets`, `merges`, `pipeline`);
  - `decide(request, facts)`: one unit start, checked in a fixed order: drain, provider pause, change slot, with the expedite exemption at the change slot;
  - `room(facts, started)`: the WIP room of one pass, which the dispatch order fills, with the expedite exemption;
  - `grant(facts)`: which waiting unit gets a free change slot;
  - `resource(start, running, limits, readings)`: whether an agent run or a gate may start now (`max_gates`, gate CPU share, tool `max_parallel`, memory, CPU target).

  `app/admission.py` gathers the facts once per pass from the state, the config, the schedule and Beads. Every caller asks the manager: the dispatch, the run loop's holds, the pipeline's `plan` and `propose` steps and early start, the bug batch apply, the slot grant, the job admission in `pool`, the read model and `orch pipeline`.
- **Every unit kind has an admission class (REQ-643).** `core/admission.py` maps each `UnitKind` to one class: `new-work`, `finishing`, `change-slot` or `change-start`. The parity row becomes a real check.
- **Resource admission moves into the manager (REQ-644).** `pool.Admission` keeps the waiting, parking and queue file. It asks the manager for the reason. `pool.Need` and `pool.Readings` become names of the core types.
- **The old paths are removed (REQ-645).** `slots.py`, `flow.wip_count`, the inner `free()` of `loop.dispatch_order` and `pool.Admission._reason` are removed. An AST test finds no read of `wip_limit` or `max_changes` and no change-slot or WIP count outside `services/admission.py` and `app/admission.py`.
- **Drain mode (REQ-646).** `orch drain [--reason TEXT]` sets the drain, `orch undrain` ends it. The drain lasts until `orch undrain`, also across a restart. While draining, orch:
  - starts no new ticket (stage 4) that belongs to no started change, expedited or not;
  - begins no pipeline run, creates no proposal, plans no change, requests no ranking and applies no new bug batch;
  - finishes everything started: reviews, answers, rework, tickets of a planned change, bug batch or mini change, merges, archives, change merges and the release pipeline.

  `orch pause --all` keeps its meaning and holds more.
- **Drain is shown (REQ-647).** `orch status` prints `Draining (set by <who> since <time>): <n> started units left` or `Drained since <time>`. `orch queue --all` names the reason `drain`. orch logs `drain: started`, then `drain complete: nothing started remains` once when the last started unit ends.
- **Modified requirements.**
  - dispatch-queue "orch queue shows why tickets wait": the reason `drain` and the order of the reasons.
  - read-model "One waiting rule" (REQ-616): the reason `drain`, and the admission reasons after the ticket's own blocks.
- **Docs.** ADR-0138, `docs/architecture.md`, `docs/architecture-target.md` (D1 done), the new guide page `docs/guide/how/drain.md`, `docs/guide/how/pauses.md` and `docs/guide/how/dispatch-order.md`, the security index, a `feature` fragment and a `changed` fragment.

New:
- CLI commands `orch drain [--reason TEXT]` and `orch undrain`, both refused inside an agent run;
- the state field `drain` (`by`, `since`, `reason`, and `complete` once drained);
- the reason code `drain` in `orch queue --json`;
- the feature `drain` (commands `drain`, `undrain`; docs `docs/guide/how/drain.md`), registered in `app/admission.py`;
- core: `AdmissionClass`, `StartRequest`, `Refusal`, `ResourceNeed`, `ResourceLimits`, `Readings` (`core/admission.py`); service: `AdmissionManager` (`services/admission.py`); composition: `app/admission.py`.

No new `orch.toml` key, hook event, notification event, Beads label, metadata key, result-file field, journal line type or dependency.

**Changed behaviour, not a breaking change.** Only when a ticket has two reasons at once, `orch queue --all` can now name a different one. A ticket that waits for a change slot and also has open sub-tickets or a held change is listed with `change-slot`, because the manager's refusal comes before the ticket's own blocks. Everything the loop starts, holds and merges stays the same. State without `drain` loads and means no drain. This needs a `changed` fragment, not an ADR for a break.

Out of scope:
- Job slots (`max_parallel` of the active profile). The pool keeps them as the capacity of its executor, together with key ownership. Design Decision 6 explains why.
- New ordering of job slots, gate slots or the merge queue, and preempting running work for expedited units (ADR-0117 Decision 7 stays).
- A drain that also stops orch once drained (`orch run` keeps running); a notification event for the drain's end.
- The ticket's own blocks (hold labels, missing programs, open sub-tickets, held changes, red targets). They are not work limits and stay in `loop.dispatchable`.
- Moving `loop.dispatchable` and the dispatch order themselves; the flow engine (F1–F3) does that.

## Capabilities

### New Capabilities

- `admission`:
  - One admission manager decides every start (REQ-642).
  - Every unit kind has an admission class (REQ-643).
  - Resource admission is decided by the manager (REQ-644).
  - The old limit paths are removed (REQ-645).
  - Drain finishes started units and starts no new one (REQ-646).
  - Drain is shown and its end is logged (REQ-647).

### Modified Capabilities

- `dispatch-queue`: "orch queue shows why tickets wait" gets the reason `drain` and the order of the reasons.
- `read-model`: "One waiting rule" (REQ-616) gets the reason `drain` and the admission reasons after the ticket's own blocks.

## Impact

- **Code:**
  - `core/admission.py` (new): the types and the class map.
  - `services/admission.py` (new): the rules.
  - `app/admission.py` (new): the facts builder (the unit enumeration of `slots.py` moves here), the drain state, the feature registration and the manager wiring.
  - `loop.py`: `dispatchable`, `order_ready`, `dispatch_order`, `pick_ticket` and the holds of `run` ask the manager; the drain's end is logged.
  - `flow.py`: `wip_count` and `Wip` are removed; the count moves into the facts.
  - `pipeline.py`: `_early_start`, `_start_condition`, `_propose_gate`, `_propose`, `_slot_wait` and `_grant_slots` ask the manager; `_rank_triggers` in `loop.py` too.
  - `candidates.py`: `_apply_bug_batch` asks the manager.
  - `pool.py`: `Admission` asks the manager; `_reason` is removed.
  - `cli.py`: `orch drain`, `orch undrain`, `orch status`, `orch queue --all`, `orch pipeline`.
  - `app/readmodel.py`, `services/readmodel.py`: the facts, the reason `drain`, the drain status.
  - `slots.py`: removed.
  - `hooks.py`: `beads_orch.app.admission` joins `BUILTIN_FEATURE_MODULES`.
- **Tests:** unit tests for the rules with plain facts (order, expedite, drain, grant, resource reasons), the class map and the parity row, the facts builder from stubbed state, the AST guard; integration tests for `orch drain`, `orch undrain`, `orch status` and `orch queue --all` with the fake `bd`; one e2e flow where a drain finishes a reviewed ticket and starts no new one. Tests that name `slots`, `wip_count` or `_reason` move to the manager and keep their assertions.
- **Invariants:** no push, tag or branch move is added. Merges still go only through `merge_into`. No hook event is added, so "hooks never stop the loop" is untouched. Limits are decided from priorities, labels, expedite marks, state fields and machine readings, never from ticket text.
