# Design

## Context

This design fits these code facts (develop at e6974685):
- **WIP.** `loop.dispatch_order` reads `C.general["wip_limit"]` and computes the room once per call in its inner `free()` from `flow.wip_count(open_by_db, runs, has)` and the new-work keys started in this pass. `loop.order_ready` reads the limit again to skip the room for a lone row. `app/readmodel.build` reads it a third time and computes the room the same way (REQ-549: one count). The hold line `new work waits: …` is logged once per change of the counted set (`_WIP` memo).
- **Change slots.** `slots.py` enumerates the units (`in_flight` entries, `BugBatchRecord`s not waiting, open `MiniChangeRecord`s), counts them against `max_changes`, ranks waiting units by `(priority, since, key)` (`_rank_key`), and decides `may_plan` and `grant`. `pipeline._early_start`, `_propose_gate` and `_slot_wait` read `max_changes` themselves; `candidates._apply_bug_batch` marks a new record waiting; `loop.dispatchable` holds the members of a waiting record with the reason `change-slot`.
- **Pauses and holds.** `loop.run` reads `dispatch_pause` (`orch pause --all`) and `schedule.update(...).hold` each pass; a held pass makes `pick_ticket` return nothing. `loop.dispatchable` holds a ticket whose every tool's provider is paused (`provider-paused`). The `merges` and `pipeline` holds skip the merge pass and the pipeline ticks.
- **Resources.** `pool.Admission.admit` waits in a condition loop and asks `_reason(start, limits, readings, swap)` for every waiting start: `max_gates`, the tool limit, the gate CPU share, the memory reserve, swap growth and the CPU target. `pool.Pool` holds the job slots (`max_parallel`) and the key ownership.
- **Expedite.** `flow.expedite_rank` and `flow.in_tree` tell whether a mark covers a candidate; `slots.ticket_marked` and `gitops.change_expedited` do the same for bug batches and changes.
- **Stages.** `flow.stage` gives 1 for reviews and answers, 2 for rework, 3 for a ticket in a started tree or the active proposal, and 4 for new work (REQ-548).

Security contracts touched: none. Ticket text still never becomes code or arguments. The manager decides from priorities, labels, expedite marks, state fields, the config, the schedule and machine readings.

## Goals / Non-Goals

Goals:
- One module holds every work-limit rule; every caller asks it.
- Every unit kind has a known admission class.
- A drain finishes started work and starts nothing new.
- Feature parity: the loop starts, holds and merges exactly what it does today, outside a drain.

Non-goals:
- Moving the job slots or the key ownership out of the pool.
- Moving the dispatch order or the ticket's own blocks out of `loop`.
- New limits, new keys or a new order of starts.

## Decisions

### Decision 1: One pure service with five questions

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
- **A class per limit (WipLimiter, SlotLimiter, …).** The candidate asks for one place; five small classes give five places again.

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

### Decision 4: Every unit kind has an admission class

`core/admission.py` maps each `UnitKind` to an `AdmissionClass`:

| Class | Kinds | Limits |
|---|---|---|
| `new-work` | ticket, work package | WIP limit at stage 4; drain at stage 4 outside a started change |
| `finishing` | review, question, archive, resolution, release run | pauses and holds only |
| `change-slot` | change, mini change, bug batch | `max_changes`; drain for a new one |
| `change-start` | pipeline run, ranking, proposal | drain; schedule `pipeline` hold |

A ticket's stage refines its class: stages 1–3 finish work and pass the WIP limit and the drain. A mini change takes a slot without waiting (REQ-574). The map is total; a new `UnitKind` without a class fails the parity row, which keeps the matrix's promise.

Rejected: **classes computed from the record at runtime only.** The parity row needs a total, static answer per kind.

### Decision 5: Resource admission is a rule of the manager

`resource(start, running, limits, readings, swap)` returns today's reason texts of `pool.Admission._reason`, in the same order: `max_gates`, the tool limit, no estimate, memory reserve, swap growth, gate CPU share, CPU target. The types it reads (`ResourceNeed`, `ResourceLimits`, `Readings`) live in `core/admission.py`. `pool.Need` and `pool.Readings` become names of these types, so callers and tests keep their imports. `pool.Admission` keeps the condition loop, the parking (ADR-0098), the queue file and the RSS headroom reading, and calls the manager for each waiting start.

Rejected: **moving the wait loop into the service.** A service may not block or start threads (layer rules). The loop is mechanism, not a limit.

### Decision 6: Job slots stay in the pool

`pool.Pool` keeps `max_parallel` and the key ownership. A job slot is the capacity of the executor, not a work limit of a unit: every job kind takes one, and the key ownership (a ticket, a target branch, a pipeline) is a lock. The manager reads `max_parallel` only for `orch status`.

Rejected: **the manager owns the job slots.** It would have to track thread lifetimes and the parking of ADR-0098, which are the pool's state.

### Decision 7: Drain holds new units and finishes started ones

`orch drain [--reason TEXT]` writes `s["drain"] = {"by", "since", "reason"}`. `orch undrain` removes it. Both are refused inside an agent run (`REFUSED_IN_AGENT_RUN`), like `orch pause`. The drain has no end time: it lasts until `orch undrain`, also across a restart.

While a well-formed drain is set, `decide` refuses with `drain`:
- a stage-4 ticket (any kind, expedited or not) that belongs to no unit holding a change slot;
- a new pipeline run (start condition, early start, a pending `orch pipeline start`, which stays queued);
- the `propose` step before its proposal exists, and the `plan` step;
- a new ranking request and a new bug batch apply.

It admits: tickets at stages 1–3, tickets of a planned change, a bug batch holding a slot and a mini change, merges, archives, change merges, the `approve-proposal`, `close-candidates`, command and human steps, and the release pipeline. A malformed `drain` entry is logged once and treated as absent, as `dispatch_pause` is (ADR-0030 Decision 5).

`orch pause --all` keeps its meaning: it also holds reviews, rework and every agent run. `orch unpause` does not end a drain.

Rejected:
- **`orch pause --all --finish`.** A pause has an end and holds every agent run; a drain is the opposite rule for started work. One flag that inverts the meaning of the other is easy to misread.
- **Expedited new work passes the drain.** The operator drains to stop new work; an expedite mark from earlier would undo that.
- **A drained orch exits.** The operator may want to watch, answer questions or approve merges; exiting is a separate decision.

### Decision 8: The end of a drain is known and shown

A drain is complete when, in one pass, no job runs and no started unit remains: no open ticket at stages 1–3 or with `awaiting-review` or `ready-to-merge`, no unit holding a change slot, and no pipeline or release run between its first and its last step. orch logs `drain: started` when it first sees the drain. Then it logs `drain complete: nothing started remains` once and writes `"complete": <time>` into the drain entry. A unit that starts again (a reopened ticket) clears `complete` and logs `drain: started units again`.

`orch status` prints `Draining (set by <who> since <time>, <reason>): <n> started units left` or `Drained since <time>`. `orch queue --all` lists a held ticket with `drain`. The read model gives both from the same facts.

Rejected: **a notification event `drained`.** It adds a hook and notification event; the candidate asks for the mode, and the log line and `orch status` show the end.

### Decision 9: The old paths go in the same change

`slots.py`, `flow.wip_count` with `flow.Wip`, the inner `free()` of `dispatch_order` and `pool.Admission._reason` are removed. The unit enumeration of `slots.py` moves to `app/admission.py`; `change_merge_priority` moves to `services/admission.py`, and `gitops` re-exports it. `tests/unit/test_admission_boundary.py` scans `src/beads_orch` and fails on:
- a read of the keys `wip_limit` or `max_changes` outside `app/admission.py`, `config.py`, `confkeys.py` and `doctor.py`;
- a comparison against `max_gates` outside `services/admission.py`;
- a module `slots`, a function `wip_count` or a method `_reason` in `pool`.

Rejected: **keeping `slots.py` as a facade.** That keeps two live paths, which migration rule 1 forbids.

## Invariants

- **No push, tags or branch moves:** unchanged. The manager writes nothing; `app/admission.py` writes only orch's state (`drain`, the slot grant).
- **Merges only through `merge_into`:** unchanged. Admission decides when work starts, never how it merges. A drain never holds a merge.
- **Hooks never stop the loop:** no hook event is added. A failing facts read is logged and treated as "refuse new work, admit started work" for that pass, so a failure never starts more than today.
- **Untrusted text:** the drain's `reason` is cut to 200 characters without control characters (`clean_reason`), shown as data and never used as an argument.
- **No deadlock:** a drain holds only new units; every started unit can still finish. The change-slot rules of ADR-0117 are unchanged.

## Risks / Trade-offs

- **A forgotten drain stops new work silently.** Mitigation: `orch status` shows it first, the log says `drain complete`, and the drain line names who set it.
- **The reason order of `orch queue --all` changes for tickets with two reasons.** Mitigation: a `changed` fragment names it; the loop's starts are unchanged and the parity tests check that.
- **A large refactor across five modules.** Mitigation: the tasks switch one caller group at a time, and the existing tests of each group keep their assertions.

## Migration

State without `drain` loads unchanged. No `orch.toml` key changes. `pool.Need` and `pool.Readings` stay importable. `gitops.change_merge_priority` stays importable.
