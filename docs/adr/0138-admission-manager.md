# ADR-0138: One admission manager decides every start, every unit kind has an admission class, and a drain finishes started work

Status: Accepted · Date: 2026-11-06 · Candidate `beads-orch-uyhw` · Spec `openspec/changes/admission-manager` (new capability `admission`, ADDED REQ-642 to REQ-647; MODIFIED `dispatch-queue` "orch queue shows why tickets wait" and `read-model` "One waiting rule", REQ-616) · Implements [ADR-0119](0119-target-architecture.md) Decision 5 (step D1) for the admission manager · Amends [ADR-0030](0030-short-commands-and-manual-pause.md) Decision 5 (a drain beside `orch pause --all`), [ADR-0117](0117-work-limits.md) Decision 10 (the change-slot rules move into the manager, unchanged) and [ADR-0046](0046-parallel-dispatch.md) Decision 6 (the resource checks move into the manager, unchanged) · Builds on [ADR-0021](0021-dispatch-order-wip-limit-and-expedite.md) (WIP limit and expedite), [ADR-0098](0098-pool-admission.md) (parking), [ADR-0110](0110-dispatch-hold.md) (the hold line) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0146](0146-release-gate-first.md): context goal/non-goal: waiting release gate goes first and holds other gates. Edited in place: 2026-11-09 (beads-orch-7jlh8): gate waits behind a target's first gate count toward WIP; stage-3 starts held (changes D2, D4).

## Context

This is step D1 of the architecture rework. The user approved the rework on 2026-11-05 ([ADR-0119](0119-target-architecture.md)). ADR-0119 Decision 5 asks for one admission manager that decides whether a unit may start. Steps A1, C1, P1, A2, C2, E1, B1 and C3 are done. The parity row "every unit kind counts in admission" in `tests/unit/test_architecture_parity.py` is still a strict xfail that names this candidate (`beads-orch-uyhw`).

The layer rules of `docs/architecture-target.md` apply: `core` holds plain types, a service imports only `core`, `ports` and `services`, starts no process, touches no file and never blocks; `app` is the composition root. Migration rule 1 asks each step to remove the old path it replaces.

Facts behind this decision (proposal "Why", develop, 2026-11-06):

- **WIP.** `loop.dispatch_order` reads `wip_limit` and computes the WIP room in its inner `free()` from `flow.wip_count`. `loop.order_ready` and `app/readmodel.build` read `wip_limit` again: **3 reads** in all. `flow.wip_count` counts the reviews, the queued merges, the merging ticket and the running new work.
- **Change slots.** `slots.py` (**339 lines**) enumerates the units, counts them against `max_changes` and decides `may_plan` and `grant`. `pipeline.py` reads `max_changes` itself at **3 sites** (`_early_start`, `_propose_gate`, `_slot_wait`), and `candidates._apply_bug_batch` and `loop.dispatchable` read the slot count again.
- **Resources.** `pool.Admission._reason` decides `max_gates`, the gate CPU share, the tool limit, memory and CPU.
- **Pauses and holds.** Provider pauses, `orch pause --all` and the schedule holds (`tickets`, `merges`, `pipeline`) are checked inline in `loop.run`, `loop.dispatchable` and `cli`.
- **Tests.** **25 test files** name `wip_count`, `slots.may_plan`, `slots.grant`, `Admission` or `_reason`.
- **No way to finish work without starting new work.** User need of 2026-11-05: before an upgrade or a break, the operator wants orch to finish what it started and start nothing new. Today only `orch pause --all` exists ([ADR-0030](0030-short-commands-and-manual-pause.md) Decision 5). It also holds reviews, rework and every other agent run, so started work stops half done.

Code facts the design fits (design "Context", develop `e6974685`):

- `loop.dispatch_order` computes the room once per call; the hold line `new work waits: …` is logged once per change of the counted set (`_WIP` memo).
- `slots.py` ranks waiting units by `(priority, since, key)` (`_rank_key`); `loop.dispatchable` holds the members of a waiting record with the reason `change-slot`.
- `loop.run` reads `dispatch_pause` and `schedule.update(...).hold` each pass; a held pass makes `pick_ticket` return nothing. `loop.dispatchable` holds a ticket whose every tool's provider is paused (`provider-paused`). The `merges` and `pipeline` holds skip the merge pass and the pipeline ticks.
- `pool.Admission.admit` waits in a condition loop and asks `_reason(start, limits, readings, swap)` for every waiting start. `pool.Pool` holds the job slots (`max_parallel`) and the key ownership.
- `flow.expedite_rank` and `flow.in_tree` tell whether a mark covers a candidate; `slots.ticket_marked` and `gitops.change_expedited` do the same for bug batches and changes.
- `flow.stage` gives 1 for reviews and answers, 2 for rework, 3 for a ticket in a started tree or the active proposal, and 4 for new work (REQ-548).

**No saving is claimed.** The change adds no process start, `bd` call or git call. Facts that cost a `bd` read stay lazy, as today: the WIP count reads the open tickets only when a new ticket asks for room.

**Coverage of the candidate.** `beads-orch-uyhw`: full.

Goals: one module holds every work-limit rule and every caller asks it; every unit kind has a known admission class; a drain finishes started work and starts nothing new; outside a drain the loop starts, holds and merges exactly what it does today.

Non-goals: moving the job slots or the key ownership out of the pool (Decision 6); moving the dispatch order or the ticket's own blocks (hold labels, missing programs, open sub-tickets, held changes, red targets) out of `loop` (the flow engine F1–F3 does that); new limits, new keys or a new order of starts; preempting running work for expedited units ([ADR-0117](0117-work-limits.md) Decision 7 stays); a drain that also stops orch once drained; a notification event for the drain's end.

*Amendment 2026-11-07:* Amended by [ADR-0146](0146-release-gate-first.md) (release gate first): for gate admission only, the goal "starts, holds and merges exactly what it does today" and the non-goal "a new order of starts" no longer hold. A waiting release gate goes first (REQ-673), and other gates wait with `waiting for release gate` while it waits for gate room (REQ-674); both are rules of `AdmissionManager` (REQ-644 modified). Every other start keeps today's order.

*Amendment 2026-11-09 (beads-orch-7jlh8):* The WIP count also holds the gate waits behind the first of a target's queue, and the room then holds stage-3 agent runs too. Per target branch (a base branch or a change's integration branch) the starts waiting for gate capacity (attempt and merge gates) form a queue in waiting order. The first gate of each queue is not counted: nothing can move its target before it. Every later ticket counts as WIP (once, and not again when it is already in review, queued for merge, merging or running new work), because unmerged work beyond the first moves the target under the others and causes conflicts and send-backs. While WIP is at `wip_limit` and at least one such gate wait counts, no stage-3 ticket starts an agent run either (stage 4 is held as before); reviews, answers and expedited units keep their exemption. The log line `new work waits` and `orch status` name the counted gate waits per target.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/admission-manager`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/admission-manager). The ids are the reserved ones of the new capability `admission`. Their index lines in the security requirements are written by the security architect's ticket of this change.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-642 | One admission manager decides every start | admission | ADDED |
| REQ-643 | Every unit kind has an admission class | admission | ADDED |
| REQ-644 | Resource admission is decided by the manager | admission | ADDED |
| REQ-645 | The old limit paths are removed | admission | ADDED |
| REQ-646 | Drain finishes started units and starts no new one | admission | ADDED |
| REQ-647 | Drain is shown and its end is logged | admission | ADDED |
| — | orch queue shows why tickets wait (the reason `drain` and the order of the reasons) | dispatch-queue | MODIFIED |
| REQ-616 | One waiting rule (the reason `drain`; the admission reasons come after the ticket's own blocks only where Decision 2 says) | read-model | MODIFIED |

## Decision

### Decision 1: One pure service with five questions (REQ-642)

`services/admission.py` holds `AdmissionManager`, standard library only, with no I/O. It answers five questions, each from facts it is given:

| Question | Used by |
|---|---|
| `hold(work, facts) -> Refusal \| None` for `tickets`, `merges`, `pipeline`, `summary` | `loop.run` each pass, `cli` status |
| `decide(request, facts) -> Refusal \| None` for one unit start | `loop.dispatchable`, `pipeline`, `candidates`, `loop._rank_triggers` |
| `room(facts, started) -> int` | `loop.order_ready`, `loop.dispatch_order`, the read model |
| `grant(facts) -> list[UnitRef]` | `pipeline._grant_slots` |
| `resource(start, running, limits, readings, swap) -> str` | `pool.Admission.admit` |

A `Refusal` has a `code` (the reason codes of today: `paused`, `schedule-hold`, `drain`, `provider-paused`, `change-slot`, `wip`) and a `detail` text equal to today's text.

Rejected:

- **One `decide` for everything.** The WIP room is a pass-wide number that `flow.order` uses to place several held tickets, and a resource wait loops inside a job thread with fresh readings. Forcing both into one per-request call would recount the WIP per ticket (more `bd` reads) or move the wait loop into a service, which may not block.
- **A class per limit (`WipLimiter`, `SlotLimiter`, …).** The candidate asks for one place; five small classes give five places again.

### Decision 2: The order of the checks in `decide`

`decide` checks in this order and returns the first refusal:

1. **drain** (Decision 7);
2. **provider pause**: every tool of the request's role belongs to a paused provider;
3. **change slot**: the request belongs to a record that waits for a slot, or it asks for a new slot (`plan`, a new bug batch) and the count is at or over `max_changes`, or a waiting unit ranks first. An expedited request skips this check (REQ-575).

The WIP limit is not a per-request check: `room` gives the pass-wide room, and `flow.order` places the held stage-4 tickets within it, as today. An expedited ticket, a `review`, `answer` or `rank` ticket and stages 1–3 take no room (REQ-548, REQ-553). So the WIP reason keeps its place after the dispatch filters and the running ancestor.

The pass-wide holds (`orch pause --all`, the schedule) are answered by `hold`, before any `decide`, as today.

`loop.dispatchable` calls `decide` at the place of today's provider check, after the hold labels and the missing program, and before open sub-tickets, held changes and a red target. So a ticket with two reasons can now be listed with `change-slot` where today it shows `sub-tickets` or `change-held`. Nothing that starts or waits changes.

Rejected:

- **Calling `decide` after all of the ticket's own blocks.** A provider pause would then be listed after open sub-tickets, which changes the reason of more tickets: every role with a paused provider.
- **Keeping two calls, one for the provider and one for the slot.** That leaves the order of the limits in `loop`, not in the manager.

### Decision 3: Facts are gathered once per pass, costly facts stay lazy

`app/admission.py` builds `AdmissionFacts` once per pass from `state.json`, `C`, `schedule.current()` and Beads:

- the dispatch pause, the schedule hold, the drain and the active provider pauses;
- per repo with a pipeline: `max_changes`, the units holding a slot and the waiting units with their priorities (the enumeration of `slots.units` and `slots.waiting`, moved);
- `wip_limit` and a lazy WIP count: the open tickets of every repo are read only when a stage-4 ticket asks for room, as `free()` does today;
- the expedite marks;
- a ticket's stage, computed for `decide` only while a drain is set, from the open rows the dispatch reads anyway.

The builder reads `bd` only where today's code does: the slot enumeration with `read_tickets` in the pipeline's slot checks and grant, and the open rows for the WIP count. The facts of one pass are reused by the read model of that pass's commands.

Rejected: **an eager facts object.** It would read the open tickets of every repo in every pass, also when no new ticket is ready. That is more `bd` calls than today.

### Decision 4: Every unit kind has an admission class (REQ-643)

`core/admission.py` maps each `UnitKind` to an `AdmissionClass` in `CLASS_OF`:

| Class | Kinds | Limits |
|---|---|---|
| `new-work` | ticket, work package | WIP limit at stage 4; drain at stage 4 outside a started change |
| `finishing` | review, question, archive, resolution, release run | pauses and holds only |
| `change-slot` | change, mini change, bug batch | `max_changes`; drain for a new one |
| `change-start` | pipeline run, ranking, proposal | drain; schedule `pipeline` hold |

A ticket's stage refines its class: stages 1–3 finish work and pass the WIP limit and the drain. A mini change takes a slot without waiting (REQ-574). The map is total; a new `UnitKind` without a class fails the parity row, which keeps the matrix's promise.

Rejected: **classes computed from the record at runtime only.** The parity row needs a total, static answer per kind.

### Decision 5: Resource admission is a rule of the manager (REQ-644)

`resource(start, running, limits, readings, swap)` returns today's reason texts of `pool.Admission._reason`, in the same order: `max_gates`, the tool limit, no estimate, memory reserve, swap growth, gate CPU share, CPU target. The types it reads (`ResourceNeed`, `ResourceLimits`, `Readings`) live in `core/admission.py`. `pool.Need` and `pool.Readings` become names of these types, so callers and tests keep their imports. `pool.Admission` keeps the condition loop, the parking ([ADR-0098](0098-pool-admission.md)), the queue file and the RSS headroom reading, and calls the manager for each waiting start.

Rejected: **moving the wait loop into the service.** A service may not block or start threads (layer rules). The loop is mechanism, not a limit.

### Decision 6: Job slots stay in the pool

`pool.Pool` keeps `max_parallel` and the key ownership. A job slot is the capacity of the executor, not a work limit of a unit: every job kind takes one, and the key ownership (a ticket, a target branch, a pipeline) is a lock. The manager reads `max_parallel` only for `orch status`.

Rejected: **the manager owns the job slots.** It would have to track thread lifetimes and the parking of ADR-0098, which are the pool's state.

### Decision 7: Drain holds new units and finishes started ones (REQ-646)

`orch drain [--reason TEXT]` writes `s["drain"] = {"by", "since", "reason"}`. `orch undrain` removes it. Both are refused inside an agent run (`REFUSED_IN_AGENT_RUN`), like `orch pause`. The drain has no end time: it lasts until `orch undrain`, also across a restart.

While a well-formed drain is set, `decide` refuses with `drain`:

- a stage-4 ticket (any kind, expedited or not) that belongs to no unit holding a change slot;
- a new pipeline run (start condition, early start, a pending `orch pipeline start`, which stays queued);
- the `propose` step before its proposal exists, and the `plan` step;
- a new ranking request and a new bug batch apply.

It admits: tickets at stages 1–3, tickets of a planned change, a bug batch holding a slot and a mini change, merges, archives, change merges, the `approve-proposal`, `close-candidates`, command and human steps, and the release pipeline. A malformed `drain` entry is logged once and treated as absent, as `dispatch_pause` is ([ADR-0030](0030-short-commands-and-manual-pause.md) Decision 5).

`orch pause --all` keeps its meaning: it also holds reviews, rework and every agent run. `orch unpause` does not end a drain.

Rejected:

- **`orch pause --all --finish`.** A pause has an end and holds every agent run; a drain is the opposite rule for started work. One flag that inverts the meaning of the other is easy to misread.
- **Expedited new work passes the drain.** The operator drains to stop new work; an expedite mark from earlier would undo that.
- **A drained orch exits.** The operator may want to watch, answer questions or approve merges; exiting is a separate decision.

### Decision 8: The end of a drain is known and shown (REQ-647)

A drain is complete when, in one pass, no job runs and no started unit remains: no open ticket at stages 1–3 or with `awaiting-review` or `ready-to-merge`, no unit holding a change slot, and no pipeline or release run between its first and its last step. orch logs `drain: started` when it first sees the drain. Then it logs `drain complete: nothing started remains` once and writes `"complete": <time>` into the drain entry. A unit that starts again (a reopened ticket) clears `complete` and logs `drain: started units again`.

`orch status` prints `Draining (set by <who> since <time>, <reason>): <n> started units left` or `Drained since <time>`. `orch queue --all` lists a held ticket with `drain`. The read model gives both from the same facts.

Rejected: **a notification event `drained`.** It adds a hook and notification event; the candidate asks for the mode, and the log line and `orch status` show the end.

### Decision 9: The old paths go in the same change (REQ-645)

`slots.py`, `flow.wip_count` with `flow.Wip`, the inner `free()` of `dispatch_order` and `pool.Admission._reason` are removed. The unit enumeration of `slots.py` moves to `app/admission.py`; `change_merge_priority` moves to `services/admission.py`, and `gitops` re-exports it. `tests/unit/test_admission_boundary.py` scans `src/beads_orch` and fails on:

- a read of the keys `wip_limit` or `max_changes` outside `app/admission.py`, `config.py`, `confkeys.py` and `doctor.py`;
- a comparison against `max_gates` outside `services/admission.py`;
- a module `slots`, a function `wip_count` or a method `_reason` in `pool`.

Rejected: **keeping `slots.py` as a facade.** That keeps two live paths, which migration rule 1 forbids.

### What this implements and amends

- [ADR-0119](0119-target-architecture.md) Decision 5: implemented for the admission manager (step D1).
- [ADR-0030](0030-short-commands-and-manual-pause.md) Decision 5: the drain (Decision 7) stands beside `orch pause --all`, which keeps its meaning; the pause and the schedule holds are answered by `AdmissionManager.hold`. ADR-0030 carries an amendment note.
- [ADR-0117](0117-work-limits.md) Decision 10: the change-slot rules (Decisions 1–8) move from `slots.py` into `services/admission.py` and `app/admission.py`, unchanged; `slots.py` is removed. ADR-0117 carries an amendment note.
- [ADR-0046](0046-parallel-dispatch.md) Decision 6: the resource checks (and the count limits `max_gates` and the tool `max_parallel` of Decision 3) move from `pool.Admission._reason` into `AdmissionManager.resource`, unchanged; the wait, the parking and the job slots stay in `pool`. ADR-0046 carries an amendment note.

## Invariants

- **No push, tags or branch moves:** unchanged. The manager writes nothing; `app/admission.py` writes only orch's state (`drain`, the slot grant).
- **Merges only through `merge_into`:** unchanged. Admission decides when work starts, never how it merges. A drain never holds a merge.
- **Hooks never stop the loop:** no hook event is added. A failing facts read is logged and treated as "refuse new work, admit started work" for that pass, so a failure never starts more than today.
- **Untrusted text:** the drain's `reason` is cut to 200 characters without control characters (`clean_reason`), shown as data and never used as an argument. Limits are decided from priorities, labels, expedite marks, state fields, the config, the schedule and machine readings, never from ticket text.
- **No deadlock:** a drain holds only new units; every started unit can still finish. The change-slot rules of ADR-0117 are unchanged.

## Consequences and risks

- **A forgotten drain stops new work silently.** Mitigation: `orch status` shows it first, the log says `drain complete`, and the drain line names who set it.
- **The reason order of `orch queue --all` changes for tickets with two reasons.** A ticket that waits for a change slot and also has open sub-tickets or a held change is listed with `change-slot`, because the manager's refusal comes before the ticket's own blocks. Mitigation: a `changed` fragment names it; the loop's starts are unchanged and the parity tests check that.
- **A large refactor across five modules.** Mitigation: the tasks switch one caller group at a time, and the existing tests of each group keep their assertions (migration rule 2). Tests that name `slots`, `wip_count` or `_reason` move to the manager or the facts builder.
- **Security.** No new subprocess, push, tag, input path or plugin-loading path. The two new commands are refused inside an agent run like `orch pause`; the drain's reason is cleaned and shown as data. The requirement-index lines are the security architect's ticket of this change.

## Migration plan

State without `drain` loads unchanged and means no drain. No `orch.toml` key changes. `pool.Need` and `pool.Readings` stay importable. `gitops.change_merge_priority` stays importable. No action for workspaces.

New: the CLI commands `orch drain [--reason TEXT]` and `orch undrain`; the state field `drain` (`by`, `since`, `reason`, and `complete` once drained); the reason code `drain` in `orch queue --json`; the feature `drain`. No new `orch.toml` key, hook event, notification event, Beads label, metadata key, result-file field, journal line type or dependency. This is changed behaviour, not a breaking change, and needs a `feature` and a `changed` fragment, not an ADR for a break.

**Rollback:** an older orch ignores the `drain` field and starts new work again.

**Plan deviation from `tasks.md`.** The feature `drain` is registered, and `docs/guide/how/drain.md` is written, by the ticket that adds `orch drain` (task 5.1), not by the facts ticket (task 3.1). The mechanism-guide test (`tests/unit/test_mechanism_guide.py`) fails on a registered feature without a guide page, and the page can only describe a command that exists. Task 3.1 keeps `drain_entry`, `set_drain`, `clear_drain`, `drain_progress` and `manager()` in `app/admission.py`; task 5.1 adds the `register_feature("drain", ...)` call there (commands `drain`, `undrain`; docs `docs/guide/how/drain.md`, `docs/reference/cli.md`; `default_on=True`), adds `beads_orch.app.admission` to `hooks.BUILTIN_FEATURE_MODULES` (ADR-0095 Decision 5) and writes the guide page.

## Implementation guidance

Tickets follow `openspec/changes/admission-manager/tasks.md`, with the deviation above. Modules and signatures:

- `core/admission.py` (new, stdlib only, frozen dataclasses):
  - `AdmissionClass = Literal["new-work", "finishing", "change-slot", "change-start"]`; `CLASS_OF: Mapping[UnitKind, AdmissionClass]`, total over `UnitKind` (Decision 4).
  - `StartRequest(kind: UnitKind, key: str, db: str, role: str | None, stage: int | None, expedited: bool, record: str | None, new_slot: bool)`.
  - `Refusal(code: Literal["paused", "schedule-hold", "drain", "provider-paused", "change-slot", "wip"], detail: str)`.
  - `ResourceNeed`, `ResourceLimits`, `Readings`: the fields of today's `pool.Need`, the profile and tool limits, and `pool.Readings`.
- `services/admission.py` (new; imports `core` only): `AdmissionFacts` (Decision 3; the lazy WIP count is a `Callable[[], WipCount]` given by `app`) and `AdmissionManager` with `hold(work, facts)`, `decide(request, facts)`, `room(facts, started)`, `grant(facts)`, `resource(start, running, limits, readings, swap)`, with today's codes and texts from `loop.dispatchable`, `loop.dispatch_order`, `slots.may_plan`, `slots.grant`, `pipeline._slot_wait` and `pool.Admission._reason`. `change_merge_priority` and the rank key `(priority, since, key)` move here.
- `app/admission.py` (new): `facts(s, now, *, read_tickets=False) -> AdmissionFacts` (the enumeration of `slots.units`, `slots.waiting`, `slots.in_flight_of`, `slots.plan_name` and the count of `flow.wip_count`, moved); `drain_entry(s) -> dict | None` (well-formed drain or None; a malformed one logged once); `set_drain(s, by, reason)`; `clear_drain(s)`; `drain_progress(s, facts, jobs_running) -> int` (started units left; writes or clears `complete`, Decision 8); `manager() -> AdmissionManager`. The feature registration comes with task 5.1 (see "Plan deviation").
- Callers: `loop.dispatchable` (one `decide` at the place of the provider check, Decision 2), `loop.order_ready`, `loop.dispatch_order`, `loop.pick_ticket`, the holds of `loop.run` and the drain log lines, `loop._rank_triggers`; `pipeline._early_start`, `_start_condition`, `_propose_gate`, `_propose`, `_slot_wait`, `_grant_slots`; `candidates._apply_bug_batch`; `pool.Admission.admit` (calls `resource`, `_reason` removed; `pool.Need`/`pool.Readings` alias the core types); `cli` (`orch drain`, `orch undrain`, `orch status`, `orch queue --all`, `orch pipeline`); `app/readmodel.py` and `services/readmodel.py` (the facts, the reason `drain`, the drain status).
- Removed: `slots.py`, `flow.wip_count`, `flow.Wip`, the inner `free()` of `loop.dispatch_order`, `pool.Admission._reason`.
- Error paths: a malformed `drain` entry is logged once (`state: malformed drain; treated as absent`) and ignored; a failing facts read is logged and that pass refuses new work and admits started work; `orch drain`/`orch undrain` inside an agent run exit with the refusal of `REFUSED_IN_AGENT_RUN`; `orch undrain` without a drain prints that no drain is set and exits 0; a `--reason` is cleaned with `clean_reason` (200 characters, no control characters).
- Tests: `tests/unit/test_admission.py` (rules with plain facts: the `decide` order, expedite over the change slot, `room` with a merging ticket and with `wip_limit = 0`, the grant order, the drain rules per class; `test_req642_…` to `test_req644_…`), `tests/unit/test_architecture_parity.py` (the admission row becomes a check), `tests/unit/test_app_admission.py` (facts from stubbed state, drain entry and progress), `tests/unit/test_admission_boundary.py` (the AST guard of Decision 9, REQ-645), integration tests for `orch drain`, `orch undrain`, `orch status`, `orch queue --all` and `orch pipeline` with the fake `bd` (REQ-646, REQ-647), and one flow in `tests/e2e/test_flow.py` where a drain finishes a reviewed ticket and starts no new one. The existing e2e flows pass unchanged.
- Docs in the same change: `docs/architecture.md` (module rows for `core/admission.py`, `services/admission.py`, `app/admission.py`; `slots.py` removed), `docs/architecture-target.md` (D1 done), `docs/guide/how/drain.md` (task 5.1), `docs/guide/how/pauses.md`, `docs/guide/how/dispatch-order.md`, a `feature` and a `changed` fragment.
