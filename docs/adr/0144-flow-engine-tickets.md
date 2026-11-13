# ADR-0144: The flow engine drives every ticket and review transition from the record's stored node

Status: Accepted · Date: 2026-11-07 · Candidate `beads-orch-r28a` · Spec `openspec/changes/flow-engine-tickets` (capability `flow-engine`, ADDED REQ-662 to REQ-666, MODIFIED REQ-648 and REQ-652, REMOVED REQ-649 to REQ-651; capability `flow-show`, MODIFIED REQ-399, REQ-400, REQ-401 and REQ-405) · Implements [ADR-0119](0119-target-architecture.md) Decision 1 (step F2) for the Ticket and Review units · Supersedes [ADR-0139](0139-flow-engine-shadow.md) Decisions 3–6 · Amends [ADR-0080](0080-flow-show.md) Decisions 1 and 2 and [ADR-0124](0124-unit-records-tickets.md) Decision 3 · Builds on [ADR-0122](0122-events-outbox.md) (outbox), [ADR-0133](0133-merge-service.md) (merge service) and [ADR-0136](0136-unit-records-questions.md) (question routing)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0157](0157-conflict-sendback-budget.md) (D2, D4): conflict-sendbacks bound; release renews used-up send-back counters; conflict edges renamed; [ADR-0161](0161-flow-engine-changes.md) (D3, D5): same effect order and refusal hold for change and archive levels in app/changeflow.

## Context

This is step F2 of the architecture rework. The user approved the rework on 2026-11-05 (ADR-0119). ADR-0119 Decision 1 says a unit changes state only by a transition of its kind's state machine. F1 (`beads-orch-26ha`, ADR-0139, archived 2026-11-07, released in v0.57.0) runs the ticket machine of `flowdef` beside the code in shadow mode. ADR-0139 "Migration plan" leaves three things to F2: the engine drives, the observation calls and the shadow go, and the review shadow becomes a Review state machine.

The layer rules of `docs/architecture-target.md` apply. `core`, `ports` and `services` use the standard library only and import no legacy module. A service starts no process and touches no file. `app` is the composition root.

Facts behind this decision (proposal "Why", develop `344dbc62`, re-checked on `a36737f8`, 2026-11-07):

- **The code still decides every transition.**
  - 21 `flowshadow.observe` calls run after the code's own decision: 12 in `kinds.py`, 5 in `gitops.py`, 2 in `loop.py`, 1 in `cli.py` (`cmd_approve`) and 1 in `app/merge.py` (`_observe_merged`).
  - The four bounds are compared in 6 places outside the engine, each with its own arithmetic:
    - `kinds._fail` (attempts): `attempts += 1`, then retry while `attempts < max_attempts`;
    - `kinds.escalate` (replans): stop when the next role has kind `replan` and `replans >= max_replans`;
    - `kinds._process_review`, review rounds (twice): `review_rounds += 1`, then escalate when `review_rounds > max_review_rounds`; the second comparison only picks the shadow's observation;
    - `kinds._process_review`, the review unit's own attempts (once): `attempts += 1`, then hold when `attempts >= max_attempts`;
    - `gitops.send_back` (send-backs): check `sendbacks >= max_sendbacks` first, then `sendbacks += 1`.
  - So a red attempt and a review round count before the check, and a send-back counts after it.
  - 42 lines of `kinds.py`, `gitops.py`, `loop.py`, `cli.py` and `app/merge.py` name the labels `awaiting-review`, `ready-to-merge` or `needs-human`.
- **No state in the records.** `TicketRecord` and `ReviewRecord` (ADR-0124) hold `attempts`, `review_rounds`, `sendbacks` and `replans`, and `ReviewRecord.review_of`, but no state-machine state. `to_unit()` returns the state `recorded`. Tickets publish no `UnitTransitioned`; only pipeline and release runs do (REQ-600).
- **The definition lacks transitions the code makes.** Bug `beads-orch-hudns` (2026-11-07) names two:
  - a retried ticket is dispatched again from `implement`;
  - an attempt that fails before the gate (no result file, unresolved base merge) has no edge.

  Reading the code finds more: a ticket closed without review because it changed nothing, an escalation to another implementer role, a ticket that waits for an answer, and the places that the inventory below adds.
- **Two checks for one fact.** `flowdef.drift()` (REQ-400) checks that the ticket level's code references resolve and that each bound key is read somewhere. Once the engine runs the definition, those references and bound reads are the engine's own tables, which it checks when it is built.
- **Neighbours in flight.** B3 (`merge-service-rest`, epic `beads-orch-pf93d`) replaces `app.merge.finish_ticket`. E2 (`read-model-graph`, epic `beads-orch-z7opo`) moves the step rules of `orch graph` into `services/flowview.py`. Neither is merged on `a36737f8`. Both come before F2 in the pinned order. The inventory names today's functions, and each implementation ticket uses the place B3 or E2 moved a function to and says so in its PR.

**No saving is claimed.** The engine adds no `bd` or git call. Each transition adds one record write and one outbox entry to the `state.json` save that the code makes today at that point. The Workflow follow-up compares the `bd-calls` lines and the pass time with the week before.

**Coverage of the candidate.** `beads-orch-r28a`: full.

Goals:
- Every ticket and review state change is a transition the engine picks from `flowdef`. The code reports what happened, and the engine decides where the unit goes.
- One description of the ticket and review flow: `orch flow show`, the BPMN and `orch graph` draw the machine that runs.
- Feature parity: the same tickets take the same steps, labels, Beads status, counters, notifications and merges as today. The one exception is a cyclic `escalate_to` chain (Decision 4).
- The old path goes: the observation calls, the shadow, the bound checks in `kinds` and `gitops`, and the ticket parts of `flowdef.drift()`.

Non-goals:
- The change and pipeline levels, and the role kinds `plan`, `answer`, `rank`, `delegate` and `summary` (F3 `beads-orch-j1ot`, and their own units). The kind `replan` keeps its run; only its counter write becomes an edge (inventory, row K-31).
- Selection order, admission, the merge queue's order and question routing (ADR-0136).
- A new `orch.toml` key, label, hook event, notification event, result-file field, journal line type or dependency.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/flow-engine-tickets`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/flow-engine-tickets). The index lines in the security requirements are the security architect's part of this change (ticket "Map REQ-662 to REQ-666 in the security requirements").

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-662 | Ticket and review records carry their flow node | flow-engine | ADDED |
| REQ-663 | The engine makes every ticket and review transition | flow-engine | ADDED |
| REQ-664 | Review units run the review level | flow-engine | ADDED |
| REQ-665 | A refused transition holds the unit | flow-engine | ADDED |
| REQ-666 | Status views place units at their stored node | flow-engine | ADDED |
| REQ-648 | The flow engine computes ticket-level transitions from the definition (it now decides and counts) | flow-engine | MODIFIED |
| REQ-652 | orch flow drift reports refused transitions (was: reports the shadow differences) | flow-engine | RENAMED, MODIFIED |
| REQ-649 | Every ticket and review transition is shadowed | flow-engine | REMOVED |
| REQ-650 | Review units are shadowed at the review node | flow-engine | REMOVED |
| REQ-651 | Shadow differences are logged and journaled | flow-engine | REMOVED |
| REQ-399 | Today's flow is defined as data at four levels (was: three levels); the engine runs the ticket and review levels | flow-show | RENAMED, MODIFIED |
| REQ-400 | The flow definition stays in step with the code (no ticket or review checks in `drift()`) | flow-show | MODIFIED |
| REQ-401 | One versioned graph document for flow and instances (four levels in the JSON scenario) | flow-show | MODIFIED |
| REQ-405 | orch flow show prints the flow in five formats (`--level review`, four levels) | flow-show | MODIFIED |

## Decision

### Decision 1: The record stores its node

`TicketRecord.node` and `ReviewRecord.node` hold the unit's state: a node id of the ticket or review level, stored as `node` in the record's `state.json` entry. `to_unit()` returns it as the `UnitRecord` state. `TicketRecord` also gets the counter `escalations` (Decision 4).

A record stored without `node` gets one derived once, when it is read. The first rule that matches wins:

1. `needs-human` label: `needs-human`;
2. `ready-to-merge` label: `human-approval` when a stored approval decision says a human must approve, otherwise `merge`;
3. `awaiting-review` label, or a pending review: `review`;
4. Beads status `in_progress`: `implement`;
5. any other open ticket: `start`;
6. a review record: `start`.

The derived node is written with the record's next save. An older orch keeps `node` and `escalations` as unknown keys in `extra`.

Rejected:
- **Deriving the node from labels at every pass**, as the shadow did with its memory. Two passes can disagree, a restart forgets where the unit was, and the engine could not refuse a transition from the wrong node.
- **A separate `state.json` section for flow states.** It splits one unit's state over two places, which the record versioning of ADR-0124 is meant to avoid.

### Decision 2: `fire` picks the edge and changes the counters; the code only reports

`services/flowengine.FlowEngine.fire(state, outcome, flags) -> Transition | Refusal` is pure.
- `state` is a `FlowState(level, node, counters)`.
- Each rule of the table has three parts: the outcome, the condition, and the counter changes of its edge.
- Exactly one fitting edge gives a `Transition(edge, before, after, counters)`. No fitting edge, or more than one, gives a `Refusal(reason)`.

The engine checks the bounds with today's arithmetic (Context):
- a red attempt counts, then retry while `attempts < max_attempts`;
- a review round counts, then another round while `review_rounds <= max_review_rounds`;
- a send-back is checked against `sendbacks < max_sendbacks`, then counts;
- a review unit's failed run counts, then retry while `attempts < max_attempts`.

To keep this arithmetic in one place, a few (level, node, outcome) triples count before any condition is evaluated (`PRE_COUNT`):
- `ticket`, `attempt-gate`, `gate-red`: `attempts`, except with the flag `env-failure` (today an environment fault counts no attempt);
- `ticket`, `review`, `changes-requested`: `review_rounds`;
- `review`, `run`, `agent-failed`: `attempts`.

Every other counter change belongs to the chosen edge: it is checked before it counts (`sendbacks`, `escalations`, `replans`), or it is a reset.

The flags are `review-role`, `human-needed`, `integration` and `env-failure` (from F1), and the new `escalate-role` and `escalate-replan`. The code sets each flag from its own configuration and checks, never from ticket or agent text:
- `escalate-role`: `escalate_to` names a role whose kind is not `replan`, including a name that is not a configured role, as `kinds.escalate` treats it today;
- `escalate-replan`: `escalate_to` names a role of kind `replan`.

`app/ticketflow.fire(db, unit, outcome, *, flags=(), work=None, context=None)` does the rest:
1. it reads the record, or the `kinds._work` working copy;
2. it calls the engine;
3. it runs the edge's effect (Decision 3);
4. it saves the record with the new node and counters;
5. it publishes `UnitTransitioned(before, after)` with the saved version.

It returns the transition, so the caller can go on (for example, from `approval` to the merge queue).

Rejected:
- **Keeping the bound checks in `kinds` and `gitops` and letting the engine only check them.** That is the shadow, with two places deciding. The candidate asks the engine to drive.
- **A counter field on `flowdef.Edge`.** It would add a key to every edge of the `orch-flow` document for what is an engine rule. Outcomes and conditions already live in the rule table (ADR-0139 Decision 2).
- **Unifying the bound arithmetic** (for example, checking every bound before counting). It changes how many attempts or send-backs a ticket gets, which breaks parity.

*Amendment 2026-11-08:* the bound `conflict-sendbacks` (`general.max_conflict_sendbacks`) uses the send-back arithmetic (check `conflict_sendbacks < max_conflict_sendbacks`, then count), and the release edge `needs-human>dispatch:label removed` renews used-up send-back counters: it sets `sendbacks` and `conflict_sendbacks` to 0 where each has reached its bound. See [ADR-0157](0157-conflict-sendback-budget.md).

### Decision 3: Effects per edge, run before the save

*Amendment 2026-11-09:* [ADR-0161](0161-flow-engine-changes.md) Decision 4: the change and archive levels follow the same order (decide, run the effect, save, publish) in `app/changeflow`, with their own `EFFECTS` table; `app/changeflow` imports no effect module either.

`app/ticketflow.EFFECTS` maps every (level, edge id) of the ticket and review levels to one effect function, or to the explicit `NONE`. The key holds the level because both levels have an edge `needs-human>closed:closed`. The functions are today's code, moved out of the decision sites:
- `kinds`: request a review (`set_pending_review`, `create_child`, `link_review`, label `awaiting-review`);
- `kinds`: back to the implementer (findings, history, status `open`);
- `kinds`: an escalation (`set_role`; the engine's counter reset goes with it);
- `kinds`: the stop (`_stop_human`, with question triage);
- `gitops`: the merge queue (label `ready-to-merge`, a human-approval notification);
- `gitops`: send back (findings, history, `sent_back`, label `ready-to-merge` removed, and for `merge>implement:send-back` the role change to `impl-complex` and the `merge-blocked` notification);
- `gitops`: close without review (the `no change` close and its `UnitClosed`);
- `gitops`: target red (the `target_red` entry and its history line).

Legacy modules register their effects when they are imported. `app/ticketflow` imports none of them, which avoids an import cycle. A unit test checks two things: `EFFECTS` and the two levels have the same keys, and every registered function resolves. This replaces `OBSERVED` and the ticket part of `flowdef.drift()`.

The order is: decide, run the effect, then save and publish. If an effect raises, the record keeps its old node, and the exception takes today's path (the loop's `dispatcher error` hold). So a crash in the middle leaves the unit where today's code would have left it. Effects are idempotent (label add and remove, status set, `create_child` with its key), so running them again on the next pass is harmless.

`orch approve` runs outside the dispatcher, so it fires nothing. It stores the approval and releases a `needs-human` hold, as today. The merge queue fires `human-approved` for a unit at `human-approval` when it finds the stored approval, before it merges. So only the dispatcher writes node changes and publishes their events.

For a ticket, only effects and the holds of Decision 5 add or remove the labels `awaiting-review`, `ready-to-merge` and `needs-human`. A unit test scans `kinds.py`, `gitops.py`, `loop.py`, `cli.py` and `app/merge.py` for these labels outside the registered effects and the hold functions. The hold functions are `gitops.hold_human`, `gitops.needs_human`, `gitops.hold_after_env_fault` and `cli.cmd_approve`'s release. The scan also passes reads (`in labels(...)`, `has_label`) and the other kinds' code named in the inventory as out of scope.

Rejected:
- **Save first, then the effects.** If an effect fails, the record names a node whose labels and review ticket do not exist. Recovery would need a stored "effect pending" marker.
- **Effects per target node.** Entering `implement` after a red gate, a review, a send-back or an escalation needs different work.
- **The engine calling effects.** The service layer may not import legacy code (ADR-0119 Decision 6).

### Decision 4: The definition covers every transition the code makes

`flowdef.TICKET` gets these edges, each with its outcome and rule. The first eight come from the design. The last seven were added by the inventory below, which found places that fit no existing edge.

| Edge | Outcome | Condition, counters |
|---|---|---|
| `implement>attempt-gate:failed` | `agent-failed` | always: the run failed or returned no `done` result |
| `post-run-checks>attempt-gate:failed` | `checks-failed` | always: invalid decision, unresolved base merge, no change after a send-back |
| `implement>needs-human:cannot run` | `cannot-run` | always: environment or tool failure of the run, prompt core over budget after the claim (REQ-528) |
| `implement>replan:questions routed` | `questions-routed` | always: question routing (ADR-0136) chose the replan; resets `attempts` and `review_rounds` |
| `attempt-gate>closed:no change` | `no-change` | always: the green branch changes nothing over its base |
| `attempt-gate>implement:escalated` | `gate-red` | attempts used up, `escalate-role`, `escalations < max_escalations`; resets `attempts` and `review_rounds`, counts `escalations` |
| `review>implement:escalated` | `changes-requested` | rounds used up, `escalate-role`, `escalations < max_escalations`; same counters |
| `review>replan:rounds used up` | `changes-requested` | rounds used up, `escalate-replan`, `replans < max_replans`; resets `attempts` and `review_rounds` |
| `dispatch>needs-human:cannot run` (added) | `cannot-run` | always: before the claim, no usable tool fits the prompt core, or its size cannot be estimated (REQ-528) |
| `post-run-checks>needs-human:send-backs used up` (added) | `base-conflict` | `sendbacks >= max_sendbacks`: the base merge after the run conflicts at the limit |
| `review>needs-human:send-backs used up` (added) | `base-conflict` | `sendbacks >= max_sendbacks`: the base conflicts before the review, at the limit |
| `post-run-checks>implement:target red` (added) | `target-red` | always; bound `sendbacks`, no counter change: no change after a send-back, and the target is red through the same tests |
| `needs-human>dispatch:attempts reset` (added) | `attempts-reset` | always; resets `attempts`: question triage answered an attempts stop |
| `needs-human>dispatch:review rounds reset` (added) | `rounds-reset` | always; resets `review_rounds`: question triage answered a review-rounds stop |
| `replan>replan:replanned` (added) | `replanned` | always; bound `replans`; counts `replans`, resets `attempts` and `review_rounds`: the replan run created its tickets |

`post-run-checks>implement:target red` carries the bound `sendbacks` because it can follow only a counted send-back, and at most once per send-back. The `sent_back` marker names the base tip at the send-back, and the target-red hold ends only when the target has moved away from that tip, so the marker cannot match again.

After a failed attempt (`agent-failed`, `checks-failed`), the caller fires `gate-red` from `attempt-gate`. So every failed attempt is counted and decided in one place. This covers the second case of bug `beads-orch-hudns`. `agent-done` fires as soon as the run returned a `done` result, before the decision check, so that the post-run checks start from `post-run-checks`.

These existing rules gain a condition or counter change:
- `attempt-gate>replan` needs `escalate-replan`, and resets `attempts` and `review_rounds` (today's `kinds.escalate`);
- `attempt-gate>needs-human` holds for `env-failure`, or when the attempts are used up and no escalation applies;
- `review>needs-human` holds when the rounds are used up and no escalation applies;
- `attempt-gate>implement:red` keeps `attempts < max_attempts` after the pre-count;
- `review>implement:changes_requested` becomes `review_rounds <= max_review_rounds` after the pre-count;
- the three send-back edges into `implement` count `sendbacks`.

"No escalation applies" means: neither flag is set; or `escalate-role` with `escalations >= max_escalations`; or `escalate-replan` with `replans >= max_replans` (today's "replan limit reached").

The new bound `escalations` has no `orch.toml` key. Its value is the number of configured roles (`len(C.roles)`). It bounds the two `escalated` edges, so `flowdef.validate` accepts their cycles. An acyclic `escalate_to` chain is shorter than the number of roles, so it behaves as today. A cyclic chain, which today escalates without end, stops at `needs-human` after that many escalations. **This is the one behaviour difference**, and the `changed` fragment names it.

**Some work ends without an outcome.** The unit then stays at its node, and the loop runs the node's work again when it picks the unit:
- no tool was chosen, no worktree or claim was possible, or the provider is unavailable;
- an answer or a defect fix is awaited;
- a run was interrupted and recovered at startup;
- the merge waits (a moved target, a change not ready, a shared fix ahead).

The loop fires `selected` only for a unit at `start` or `needs-human`. A pick of a unit at `dispatch` or `implement` continues that node's work, which covers the first case of `beads-orch-hudns`. `orch flow show` lists these stays in each node's label text.

#### Transition inventory

Read on `a36737f8` from `kinds.py`, `gitops.py`, `loop.py`, `cli.py` and `app/merge.py`. Each place changes a ticket's or review ticket's label, Beads status, role or counter. "Stay" means the unit keeps its node with no outcome. "Hold" is a Decision 5 hold, which keeps the node. Rows marked **added** are the seven ticket-level edges above and the two review-level edges of Decision 6. Line numbers are those of `a36737f8`.

**kinds.py**

| # | Place | Change | Edge, stay or hold |
|---|---|---|---|
| K-1 | `kinds._process_work` → `_choose_for` → `_select_tool` / `_core_of` (580, 728) | `needs-human` (core over budget, size not estimated), status `open` | at `dispatch`: `dispatch>needs-human:cannot run` (**added**); at `implement`: `implement>needs-human:cannot run` |
| K-2 | `kinds._select_tool` (586), `handle_unavailable` (635, 657) | status `open` (no tool, provider paused) | stay at `dispatch` or `implement` |
| K-3 | `kinds._process_work` no worktree, claim refused (800–805) | none (no claim) | stay at `dispatch` or `implement` |
| K-4 | `kinds._process_work` claim (`claimed`, 804) | status `in_progress` | at `dispatch`: `dispatch>implement:dispatched`; at `implement`: stay (a retry continues `implement`) |
| K-5 | `kinds._process_work` `_refused_over` after the claim (846) | `needs-human`, status `open` | `implement>needs-human:cannot run` |
| K-6 | `kinds._route_questions` → `services.questions.route` (856–861) | role to the replan role, `attempts` and `review_rounds` reset, status `open` | `implement>replan:questions routed` (the reset moves to the edge; `route` keeps `questions_at_replan`, history and `set_role`) |
| K-7 | `kinds._process_work` waiting for an answer (863–868) | status `open` | stay at `implement` |
| K-8 | `kinds._process_work` env or tool failure (870–875) | history, `needs-human`, status `open` | `implement>needs-human:cannot run` |
| K-9 | `kinds._process_work` tester's defect (878–899) | fix child, dependency, `had_defect`, status `open` | stay at `implement` (a defect fix is awaited) |
| K-10 | `kinds._process_work` run failed or not `done` (900–912) | `_fail` | `implement>attempt-gate:failed`, then `gate-red` at `attempt-gate` |
| K-11 | `kinds._process_work` invalid decision (914–917) | `_fail` | `agent-done`, then `post-run-checks>attempt-gate:failed`, then `gate-red` |
| K-12 | `kinds._process_work` unresolved base merge (924–925) | `_fail` | as K-11 |
| K-13 | `kinds._process_work` no change after a send-back, target red (946–956) | `target_red` entry, history, status `open` | `post-run-checks>implement:target red` (**added**) |
| K-14 | `kinds._process_work` no change after a send-back (957) | `_fail` | as K-11 |
| K-15 | `kinds._process_work` base conflict after the run (961–978) | `send_back(frm="post-run-checks")`, status `open` | `post-run-checks>implement:base conflict`; at the limit `post-run-checks>needs-human:send-backs used up` (**added**) |
| K-16 | `kinds._process_work` gate environment fault (990–1000) | history, `needs-human`, status `open` | `checks-passed`, then `attempt-gate>needs-human:replans used up or env failure` with `env-failure` (no attempt counted) |
| K-17 | `kinds._process_work` gate red (1001) | `_fail` | `checks-passed`, then `gate-red` at `attempt-gate` |
| K-18 | `kinds._process_work` no change over the base (1011–1037) | close, worktree removed, `UnitClosed` | `gate-green` is replaced by `no-change`: `attempt-gate>closed:no change` |
| K-19 | `kinds._process_work` review request (1044–1088) | pending review, review child, `link_review`, `awaiting-review` | `attempt-gate>review:green` (effect: request a review); the review unit starts at `start` |
| K-20 | `kinds._process_work` no review role (1089–1092) | `merge_or_hold` | `attempt-gate>approval:no review_role`, then `approval-decided` (G-2, G-3) |
| K-21 | `kinds._fail` (314–326) | `attempts += 1`, history, status `open`, `escalate` | the engine counts (`PRE_COUNT`); `attempt-gate>implement:red`, `attempt-gate>implement:escalated`, `attempt-gate>replan:attempts used up` or `attempt-gate>needs-human:...`; history and status go to the effects |
| K-22 | `kinds.escalate` (253–271) | `set_role`, `attempts` and `review_rounds` reset, or `_stop_human` | effects of the `escalated`, `>replan` and `>needs-human` edges; the `replans` check moves to the rules |
| K-23 | `kinds._stop_human`, `triage_stop` (209–231) | `needs-human`, or a triage question without the label | effect of the `>needs-human` edges (the unit is at `needs-human` in both cases) |
| K-24 | `kinds.process_review` review without a known ticket (1322–1323) | `needs-human` on the review ticket | hold at review `start` |
| K-25 | `kinds._process_review` `_choose_for` before the claim (1344–1373, 1392–1418) | `needs-human` (REQ-528) or status `open` on the review ticket | at review `start`: `start>needs-human:cannot run` (**added**, Decision 6); at `run`: `run>needs-human:cannot run`; no tool: stay |
| K-26 | `kinds._process_review` base conflict before the review (1374–1391) | unlink, `awaiting-review` removed, review closed, `send_back(frm="review")`, status `open` | review unit: `start>closed:base conflict`, or `run>closed:base conflict` (**added**, Decision 6) when it is already at `run`; ticket: `base-conflict` from `review` gives `review>implement:base conflict` or `review>needs-human:send-backs used up` (**added**) |
| K-27 | `kinds._process_review` claim (1420) | status `in_progress` on the review ticket | at `start`: `start>run:dispatched`; at `run`: stay |
| K-28 | `kinds._process_review` `_refused_over`, env or tool failure (1438, 1464–1469) | `needs-human`, status `open` on the review ticket | `run>needs-human:cannot run`; provider unavailable (1461): stay at `run` |
| K-29 | `kinds._process_review` invalid review result (1471–1481) | review `attempts += 1`, `needs-human` at the limit, status `open` | `run>run:failed` or `run>needs-human:attempts used up` (pre-count) |
| K-30 | `kinds._process_review` verdict (1483–1530) | unlink, `awaiting-review` removed, review closed; approved: `review_tool`, `merge_or_hold`; changes: findings, `review_rounds += 1`, `escalate`, status `open` | review unit: `run>approved:approved` or `run>changes-requested:changes requested`; ticket: `approved` (`review>approval:approved`, then `approval-decided`) or `changes-requested` (`review>implement:changes_requested`, `review>implement:escalated`, `review>replan:rounds used up` or `review>needs-human:rounds used up`) |
| K-31 | `kinds._process_meta_run`, kind `replan`, success (2220–2234) | worktree removed, `replans += 1`, `attempts` and `review_rounds` reset, role `replan` → `impl-complex`, status `open`, replan change | `replan>replan:replanned` (**added**; effect `NONE`, the rest of the run stays in the kind until F3) |
| K-32 | `kinds._process_meta_run`, kind `replan`: kept-ref failure, env or tool failure, run failed (2071, 2169, 2184) | `needs-human`, status `open` | hold at `replan` (releasing it runs the replan again, as today) |
| K-33 | `kinds._process_meta_run`, kind `replan`: waiting, unavailable, no tool (2093, 2156, 2159–2164) | status `open` | stay at `replan` |
| K-34 | `kinds._answer_stop` triage escalated (1686–1692) | `needs-human` on the blocked ticket | hold at `needs-human` |
| K-35 | `kinds._answer_stop` triage answered (1693–1700) | `attempts` or `review_rounds` reset to 0 | `needs-human>dispatch:attempts reset` or `needs-human>dispatch:review rounds reset` (**added**), fired for the blocked ticket |
| K-36 | `kinds._drop_inherited_labels` (2394) | hold labels removed from new child tickets | stay at `start` (label repair of a ticket that never ran; it uses `HOLD_LABELS`, not the label names) |
| K-37 | kinds `plan` (`_spec_gap_run` 2533–2586), `answer` (1630), `rank` (`_rank_fail`, `_process_rank`), `delegate` (2606, 2637), `summary` (2652, `_summary_fail`) | labels, status, `attempts` of their own tickets | out of scope: not the ticket or review level (F3 and their own units); `_spec_gap_run`'s `attempts >= max_attempts` is a plan-level check and stays |

**gitops.py**

| # | Place | Change | Edge, stay or hold |
|---|---|---|---|
| G-1 | `gitops.hold_human`, `gitops.needs_human` (3108–3132) | `needs-human`, notification, `needs_human` event | hold functions, called by effects and by the holds |
| G-2 | `gitops.hold_for_approval`, not sticky (2822–2880) | `ready-to-merge`, notification, approval summary | effect of `approval>human-approval:human needed`; the decision (and `_fail_closed`, 2806) only sets the flag `human-needed` |
| G-3 | `gitops.merge_or_hold` (3004–3024) | `ready-to-merge` | `approval>merge:no human needed` (effect: the merge queue) |
| G-4 | `gitops.hold_for_approval`, sticky (merge-queue re-check) | `ready-to-merge` kept, notification of a new decision | stay at `merge` or `human-approval` |
| G-5 | `gitops.route_merge_failure`, wait kinds or a shared fix (3079–3082, 3086–3095) | `ready-to-merge` kept, note | stay at `merge` |
| G-6 | `gitops.route_merge_failure` hold kinds, `hold_after_env_fault` (2775–2786, 3083–3085) | `ready-to-merge` kept, `needs-human` | hold at `merge`; a change epic here is the change level (F3) |
| G-7 | `gitops.reopen_after_merge_failure` (3282–3296) | `send_back`, `ready-to-merge` removed, role `impl-*` → `impl-complex`, status `open`, `merge-blocked` notification | `merge>implement:send-back` (effect: send back), or `merge>needs-human:send-backs used up` |
| G-8 | `gitops.send_back` (3141–3169) | findings, history, `review_tool` cleared; below the limit `sendbacks += 1` and `sent_back`; at the limit `ready-to-merge` removed and `needs-human` | the engine checks and counts `sendbacks`; the writes become the send-back effect and the stop effect of the three `base-conflict`/`merge-failed` edge pairs; `frm` goes (Decision 8) |
| G-9 | `gitops.target_red` (3252–3265) | `target_red` entry, history | effect of `post-run-checks>implement:target red` (**added**, K-13) |
| G-10 | `gitops.finish_merged`, startup recovery (2462–2489) | `app.merge.finish_ticket` | `merge>merged:...` through the merge service (A-1) |
| G-11 | `gitops.finish_closed_replans` (3414–3444) | change record finished, branch deleted | `replan>closed:sub-tickets carry the work` for the replanned ticket |
| G-12 | `gitops._worktree_of`, `_gate_of`, `_record_summary`, `ticket_worktree` | `branch`, `last_gate`, approval summary, worktree | no transition (data of the current node) |
| G-13 | `gitops.exists` (3363), `_end_episode` (3934–3956), `sync_integration` (4078, 4106), `check_changes` (4160–4171) | labels and holds of change epics and resolution tickets | out of scope: change level (F3) |

**loop.py**

| # | Place | Change | Edge, stay or hold |
|---|---|---|---|
| L-1 | `loop._run_ticket_job` pick of a `work` ticket (1742–1749) | none (the processor runs) | at `start`: `start>dispatch:ready`; at `needs-human`: `needs-human>dispatch:label removed`; at any other node: stay (continue the node's work) |
| L-2 | `loop._run_ticket_job` pick of a `review` ticket | none | review unit at `needs-human`: `needs-human>run:label removed`; at `start` or `run`: stay |
| L-3 | `loop._run_ticket_job` no processor, `InstallChanged`, `CalledProcessError` (1739, 1750–1757) | `needs-human` (status `open` for `InstallChanged`) | holds: `no processor for kind`, `install changed`, `dispatcher error` |
| L-4 | `loop._recover_review` (1636–1666) | review linked, `awaiting-review` on the ticket, pending review cleared | review unit adopted at `start`; ticket: `attempt-gate>review:green` when its stored node is still `attempt-gate` (the request effect finds the review linked and does nothing more), otherwise stay at `review` |
| L-5 | startup recovery, several reviews (2003–2007) | `needs-human` | hold `several reviews of an interrupted run` |
| L-6 | startup recovery, interrupted run (2012), claim (2034), `collect` interrupt or cancelled start (2070, 2076), shutdown (2405) | status `open`, claim recovered | stay |
| L-7 | startup recovery `_finish_merged` (2009, 2031) | ticket closed by the merge epilogue | as G-10 |
| L-8 | `loop._merge_queue` (1320–1344) | the merge, or `route_merge_failure` | at `human-approval` with a stored approval: `human-approval>merge:orch approve` before the merge (moved from `cli.cmd_approve`); then A-1 or G-5 to G-7 |
| L-9 | `loop.sync_work_packages` (305–307) | system ticket and epic closed, `awaiting-repo` removed | out of scope: kind `delegate` |

**cli.py**

| # | Place | Change | Edge, stay or hold |
|---|---|---|---|
| C-1 | `cli.cmd_approve` (765–815) | approval stored, `needs-human` removed | no transition: the release of a hold; the observation goes, and the merge queue fires `human-approved` (L-8) |

**app/merge.py**

| # | Place | Change | Edge, stay or hold |
|---|---|---|---|
| A-1 | `GitMergeEffects.after_close` (`_observe_merged`, 135–146, 259) | ticket merged and closed by the merge service | `merge>merged:into base`, or `merge>merged:into integration branch` with `integration`, for the ticket merge kinds only; the effect is `NONE` (the merge service closed the ticket and removed `ready-to-merge` through `_GitopsTracker`); change kinds are F3. After B3 the call goes where B3 leaves the ticket merge epilogue |
| A-2 | `change_ready` (432) | branch of a change epic | out of scope: change level (F3) |

The edge `needs-human>closed:closed` of both levels has no site: a human closes the ticket outside orch, and its effect is `NONE`. A unit at `human-approval` whose repo stops asking for approval (a configuration change) is refused at the merge (Decision 5) rather than guessed.

**Drift tickets checked.** The F1 Workflow follow-up (`beads-orch-5drpg`) runs `orch flow drift` one week after v0.58.0 (released 2026-11-07), so it has not filed signature tickets yet. Two earlier shadow tickets exist:
- `beads-orch-hudns` (retry dispatched from `implement`; failures before the gate): covered by the stays of L-1 and K-4, and by `implement>attempt-gate:failed` and `post-run-checks>attempt-gate:failed` (K-10 to K-14). No added edge.
- `beads-orch-xz66u` (`start>dispatch` for a unit last seen at `implement`; `orch approve` in another process): the first case is covered as above. The second is covered by Decision 3 (`orch approve` fires nothing; L-8, C-1). Both are shadow memory effects that go with the shadow (Decision 8). No added edge.

A signature ticket filed later is checked against this table by the ticket that takes it. An edge it adds needs its own decision.

Rejected:
- **Turning the retry loops back to `dispatch`** (`attempt-gate>dispatch:red`). It renames four bounded edges, breaks the BPMN layout scenario of REQ-406 and REQ-402's bound scenario, and the worktree and claim checks are already the implement node's work.
- **A `waiting` node.** Every wait is a pause in a node's own work, not a step of the flow. The node would only add unbounded cycles that `validate` must excuse.
- **No bound on escalations.** `validate` would reject the cycle, and keeping today's endless escalation would need a validation exception.
- **Keeping the replan run's counter write in the kind `replan`** (instead of `replan>replan:replanned`). REQ-663 says the engine sets the counters. Counting `replans` when the ticket enters `replan` instead would count a replan run that failed and was released, which changes parity.
- **Making target red a stay at `implement`** by firing `agent-done` after the send-back check. The decision check and the base-merge check then come before `agent-done`, against the design's `post-run-checks>attempt-gate:failed`.

### Decision 5: Refused transitions and holds keep the node

*Amendment 2026-11-09:* [ADR-0161](0161-flow-engine-changes.md) Decision 6: a refused change-level or archive transition gets the same refusal hold in `app/changeflow`: the unit keeps its node, the change's epic (an Archive's archive ticket) is held with `flow: no edge for <outcome> at <node>`, one `no-rule` line is journaled, and the log shares the limit of 20 signatures.

When `fire` gets a `Refusal`:
- the unit stays at its node;
- it is held with `gitops.hold_human` and the reason `flow: no edge for <outcome> at <node>`;
- one `flow-drift` journal line is written with `kind` `no-rule`, `from` the node, `outcome`, `to` the node and `expected` `null`;
- one log line `flow refused: ...` is written per signature per process, with the limit of 20 signatures from ADR-0139 Decision 6.

The other holds are not transitions either, so they also keep the node:
- `dispatcher error`, `install changed` and `no processor for kind` (L-3);
- `several reviews of an interrupted run` (L-5);
- `review without a known ticket` (K-24);
- the replan run's own stops (K-32);
- the triage's escalation to the human (K-34);
- the merge holds of `hold_after_env_fault` (G-6).

When the human removes the label, the next pick runs the node's work again.

`orch flow drift` keeps its command, options, output, JSON schema and exit codes (REQ-652). It now reports refusals and still groups older shadow lines of the other kinds. The rate-limited log and the report move from `app/flowshadow.py` to `app/ticketflow.py`.

Rejected:
- **Guessing the most likely edge.** A wrong guess moves a branch or skips a review.
- **A `<node>>needs-human:refused` edge for every node.** It doubles the edges in the BPMN for a case that is a bug.
- **Raising and letting the loop's error path hold the ticket.** The reason would be `dispatcher error, see log`, and no journal line would name the transition.

### Decision 6: Review units run the `review` level

A new level `review` is the sub-level of the ticket node `review`, as `ticket` is of the change node `tickets`. Its nodes are `start`, `run` (task, agent), `needs-human` (wait, human), and the ends `approved`, `changes-requested` and `closed`.

| Edge | Outcome | Condition, counters |
|---|---|---|
| `start>run:dispatched` | `dispatched` | always: claimed, the reviewer runs |
| `start>closed:base conflict` | `base-conflict` | always: the reviewed branch conflicts with its base before the review |
| `run>run:failed` | `agent-failed` | counts `attempts`, then while `attempts < max_attempts` |
| `run>needs-human:attempts used up` | `agent-failed` | counts `attempts`, then when `attempts >= max_attempts` |
| `run>needs-human:cannot run` | `cannot-run` | always |
| `run>approved:approved` | `approved` | always |
| `run>changes-requested:changes requested` | `changes-requested` | always |
| `needs-human>run:label removed` | `selected` | always |
| `needs-human>closed:closed` | `closed` | always (by a human outside orch) |
| `start>needs-human:cannot run` (added) | `cannot-run` | always: before the claim, no usable tool fits the review prompt core (REQ-528) (K-25) |
| `run>closed:base conflict` (added) | `base-conflict` | always: a review unit already at `run` (a retry, or after `needs-human`) meets a base conflict before its run (K-26) |

`run>run:failed` carries the bound `attempts`, so `validate` accepts the self-loop.

When a review unit reaches `approved`, `changes-requested`, or `closed` through `base-conflict`, `app/ticketflow` fires the matching outcome for the reviewed ticket (`approved`, `changes-requested`, `base-conflict`). The ticket's counters then decide its edge. The review unit's reference is `review:<db>:<rid>`, the review ticket's own id, because it now has its own record and node. F1 keyed it by the reviewed ticket (`review:<db>:<tid>`), because the shadow had no review record. `loop._recover_review` adopts a review unit at `start` (L-4).

`orch flow show` prints four levels in the order pipeline, change, ticket, review. `docs/architecture.md` gets the generated `review` block (REQ-408 unchanged).

Rejected:
- **Keeping review units at the ticket node `review`** (ADR-0139 Decision 4). The review's own attempts and holds would stay decided in `kinds`, so Review would not be engine-driven.
- **A review level that is not shown.** The candidate asks that `orch flow show` and the BPMN come from the definition that runs.

### Decision 7: Status views read the stored node

E2's `services/flowview.step_of` returns `<level>:<node>` from the record for a ticket or review unit that has one: a ticket record gives `ticket:<node>`, a review record gives `review:<node>`.

Rows without a record keep E2's label rules: tickets never dispatched, tickets closed by a human, and rows of other kinds. E2's split of `ready-to-merge` into `approval`, `human-approval` and `merge` (REQ-660) remains the fallback for rows without a record. The instance kinds of REQ-403 are unchanged. A review instance's step is now a node of the `review` level.

Rejected:
- **Keeping the label rules for every row.** The graph would draw a classification beside the machine that runs, which the candidate removes.

### Decision 8: The old path goes in this change

Removed:
- `app/flowshadow.py`: `observe`, `OBSERVED`, the last-seen memory, and `machine()`, which moves to `app/ticketflow.py`;
- the 21 observation calls, `kinds._counts`, `kinds._held_by_gate_or_review`, `kinds._observe_verdict`, `kinds._observe_unit`, `gitops._observe_send_back` and `app.merge._observe_merged`;
- the six bound checks of the Context;
- the `frm` keyword of `gitops.send_back`, whose node now comes from the record.

`flowdef.drift()` no longer resolves the code references of the ticket and review level nodes. It no longer looks for the bound keys in module sources, because the engine's machine reads every bound value. It keeps:
- the step-template checks;
- the change level's code references (F3);
- the guards' references;
- the check of bound defaults against `templates/orch.toml`.

The ticket and review nodes keep a `code` reference for the document. It names the function that does the node's work, and the `EFFECTS` test resolves it.

The feature `flow-shadow` is renamed `flow-engine` (`default_on=True`, no keys, docs `docs/guide/how/flow-engine.md, docs/reference/cli.md`). It is registered in `app/ticketflow.py`, which replaces `app/flowshadow.py` in `hooks.BUILTIN_FEATURE_MODULES` (ADR-0095 Decision 5).

Rejected:
- **Keeping the shadow beside the engine for a release.** Migration rule 1 forbids two live implementations, and a shadow of the engine against itself shows nothing.

### What this amends

- [ADR-0119](0119-target-architecture.md) Decision 1: done for the Ticket and Review units (F2). The engine runs the ticket and review levels and stores the node in the record. F3 (`beads-orch-j1ot`) adds the change and pipeline levels. ADR-0119 carries a note.
- [ADR-0139](0139-flow-engine-shadow.md) Decisions 3–6 (observation sites, review units at the review node, drift kinds with an in-memory last-seen node, the shadow's journal and log) are superseded by Decisions 2, 5, 6 and 8 here. Decisions 1, 2 and 7 stay; their tables gain the rules and counters above. ADR-0139 carries notes.
- [ADR-0080](0080-flow-show.md) Decision 1: the engine runs the ticket and review levels of the definition. The pipeline and change levels are still a description. ADR-0080 carries a note.
- [ADR-0080](0080-flow-show.md) Decision 2: the drift check leaves the ticket and review levels (Decision 8). ADR-0080 carries a note.
- [ADR-0124](0124-unit-records-tickets.md) Decision 3: ticket and review records store `node`, and ticket records store `escalations`. `to_unit()` returns the node (Decision 1). ADR-0124 carries a note.

## Invariants

- **No push, branch move or merge** is added. Merges still go only through `adapters.git.GitVcs.merge_into`, inside the merge service. The engine runs no git command.
- **Hooks never stop the loop** is untouched: no hook event is added. `UnitTransitioned` for tickets and reviews goes through the outbox, whose subscribers (`notifications`, `journal`, `follow-up` in `app/reactions.py`) ignore these unit kinds today. A test pins this.
- **Agent output is untrusted:** orch's code chooses the outcome from the result's known `status` values and its own checks. No result or ticket text becomes an outcome, a flag or a node.
- **Layers:** `core/flow.py` and `services/flowengine.py` stay standard library only. `app/ticketflow.py` is the composition root and imports no effect module.
- **Compatibility:** no `orch.toml` key changes. `state.json` gains `node` and `escalations` in ticket entries and `node` in review entries. Older records get a node derived on read (Decision 1). The `orch-flow` document keeps `"v": 1` and gains values only.

## Consequences and risks

- **A missed transition holds a ticket.** If the inventory missed a place, the engine refuses there and holds the ticket for a human. That is visible and safe, but it stops work. The e2e flows of the test suite run every path the existing tests know, and the bound parity test runs each bound at several values.
- **Derived nodes after the upgrade.** A ticket in flight at the upgrade gets its node from its labels. A ticket whose labels disagree with its real step is refused at its next transition and held, rather than guessed. The upgrade needs a restart, so no run is in progress: an interrupted ticket is reopened at startup and derived as `start` (or `implement` while still claimed), and both continue with today's steps.
- **More outbox entries.** About ten `UnitTransitioned` per ticket. They are pruned like the others, and the follow-up watches the `state.json` size and the pass time.
- **Call-site churn in legacy modules.** The decision sites shrink to "report an outcome", and their effects move into named functions. The tests of `kinds` and `gitops` keep their assertions.
- **Effects of the other kinds.** The kinds `replan` (K-31) and `answer` (K-35) fire ticket edges for the ticket they serve. The rest of their runs stays until F3.
- **A ticket without a role in review.** Today a ticket whose role label was removed while it waited for review gets review rounds without end (`and impl_role`). With the engine its rounds are bounded, and it stops at `needs-human`. No ticket reaches this without a human edit, so it is not counted as a behaviour difference.
- **Security.** No new subprocess, push, tag, input or plugin-loading path. The refusal is a hold, never a guessed move. `orch flow drift` keeps its escaping. The threat-model and requirement-index lines are the security architect's part of this change.

## Migration plan

- **Workspaces:** no action, and no `orch.toml` change. A record without `node` gets one derived on read and stored with its next write (Decision 1).
- **state.json:** ticket entries gain `node` and `escalations`, and review entries gain `node`. An older orch keeps them as unknown keys, and rolling back loses nothing it reads.
- **Journals:** they keep their `flow-drift` lines from the shadow, and `orch flow drift` still reports them.
- **Visible:**
  - `orch flow show --level review`;
  - four levels in `orch flow show`, the BPMN and the generated diagrams in `docs/architecture.md`;
  - tickets and reviews placed at their stored node in `orch graph`;
  - the `flow:` hold reason for a refused transition;
  - the cyclic `escalate_to` stop.
- **Renamed:** the feature `flow-shadow` becomes `flow-engine`, and the guide page `docs/guide/how/flow-shadow.md` becomes `docs/guide/how/flow-engine.md`.
- **Fragment:** one `changed` fragment names the cyclic `escalate_to` difference and the stored node.
- **Later:** F3 (`beads-orch-j1ot`) takes the change level and drops the remaining parts of `flowdef.drift()`.

**Rollback:** an older orch ignores `node` and `escalations`, makes the transitions in its own code again, and writes `flow-drift` lines of the shadow kinds.

## Implementation guidance

Tickets follow `openspec/changes/flow-engine-tickets/tasks.md`. Modules and signatures:

- `core/flow.py` (standard library only), new frozen dataclasses:
  - `FlowState(level: str, node: str, counters: Mapping[str, int])`;
  - `Transition(level: str, edge: str, before: str, after: str, counters: Mapping[str, int])`;
  - `Refusal(level: str, node: str, outcome: str, reason: str)`, where `reason` is `"no edge"` or `"several edges: <ids>"`.

  `FlowMachine` keeps its fields and gets one instance per level.
- `services/flowengine.py`:
  - `Rule(outcome: str, condition: Condition, counts: tuple[str, ...] = (), resets: tuple[str, ...] = ())`;
  - `RULES: Mapping[str, Mapping[str, Rule]]`, keyed by level and then edge id: every edge of Decision 4, Decision 6 and ADR-0139 Decision 2, with the changed conditions;
  - `PRE_COUNT: Mapping[tuple[str, str, str], str]`, from (level, node, outcome) to counter, skipped for `gate-red` with `env-failure` (Decision 2);
  - the flags `escalate-role` and `escalate-replan`;
  - `FlowEngine(machine).fire(state: FlowState, outcome: str, flags: frozenset[str]) -> Transition | Refusal`.

  The engine applies the pre-count, evaluates every rule of `state.node`, and with exactly one match applies `counts` then `resets`. It does no I/O and does not import `flowdef`. `expect` and `Observation` go with the shadow.
- `flowdef.py`:
  - the 15 ticket edges of Decision 4 (`bound` set on the two `escalated` edges (`escalations`), on `post-run-checks>implement:target red` (`sendbacks`) and on `replan>replan:replanned` (`replans`));
  - the level `REVIEW` with the 11 edges of Decision 6;
  - `Bound("escalations", key=None)`, whose value is `len(C.roles)`;
  - `--level review`;
  - the stays in the node label text.
- `core/units.py`: `node: str | None` on `TicketRecord` and `ReviewRecord`, `escalations: int = 0` on `TicketRecord`, and `to_unit()` returning `node or "start"`. `store/tickets.py`: read and write `node` and `escalations`, and `derive_node(row: Mapping[str, object], rec: TicketRecord | ReviewRecord, approval: Mapping[str, object] | None) -> str`, which applies the rules of Decision 1 in order.
- `app/ticketflow.py` (new):
  - `Effect = Callable[[EffectCall], None]`, with `EffectCall(db: str, unit: UnitRef, transition: Transition, work: object | None, context: Mapping[str, object])`;
  - `NONE` and `EFFECTS: dict[tuple[str, str], Effect | None]`, plus `register(level: str, edge: str, fn: Effect) -> None`, where a second registration for one key raises `ValueError`;
  - `fire(db: str, unit: UnitRef, outcome: str, *, flags: Iterable[str] = (), work: object | None = None, context: Mapping[str, object] | None = None) -> Transition | Refusal`;
  - `machine(level: str) -> FlowMachine`, once per process from `flowdef` and the configured bounds;
  - the refusal hold, its journal line and rate-limited log, `report(...)` (moved from `app/flowshadow.py`), `reset()` for tests, and the feature `flow-engine`.
- Effect registration: `kinds.py` and `gitops.py` call `ticketflow.register(...)` at import for the effects of Decision 3. `hooks.BUILTIN_FEATURE_MODULES` names `beads_orch.app.ticketflow` instead of `beads_orch.app.flowshadow`.
- Call sites: each row of the inventory that names an edge becomes one `ticketflow.fire(...)` with a fixed outcome and the flags computed from the configuration. Each stay becomes a plain `return`, and each hold a `gitops.hold_human` call. The six bound checks and every label write outside effects and holds go. The caller reads the returned transition to go on, for example `approval` after `review>approval:approved`, or the merge after `human-approval>merge`.
- Error paths:
  - an effect that raises leaves the record unsaved at its old node and propagates;
  - a refusal holds and returns the `Refusal`, and the caller returns;
  - a malformed stored `node` (not a node of the level) reads as derived (Decision 1) and logs once per key, as ADR-0124 Decision 7 does for other fields;
  - `UnitTransitioned` publication failures are logged and never stop the loop, as for `UnitClosed` today.
- Tests:
  - `tests/unit/test_flowengine.py` (REQ-648: one case per edge of both levels, the pre-count and bound arithmetic at several values, refusals);
  - `tests/unit/test_ticketflow.py` (REQ-663 "Every edge has an effect", REQ-665, the label scan);
  - `tests/unit/test_ticket_store.py` (REQ-662: derived nodes, round trip of `node` and `escalations`);
  - `tests/unit/test_flowdef.py` (REQ-399, REQ-400, REQ-401, REQ-405);
  - `tests/unit/test_flow_drift_cli.py` (REQ-652);
  - `tests/integration/` for the work, review, approval, send-back, merge, target-red, triage-reset and replan paths with the fake `bd` (REQ-663, REQ-664);
  - `tests/e2e/test_flow.py` unchanged in what it checks, plus one flow asserting the `UnitTransitioned` sequence (REQ-662) and the cyclic `escalate_to` stop;
  - the read-model tests for REQ-666.
- Docs in the same change:
  - `docs/architecture.md`: the module map, `app/ticketflow.py` replacing `app/flowshadow.py`, and four generated flow diagrams;
  - `docs/architecture-target.md`: F2 done;
  - `docs/guide/how/flow-engine.md` and `docs/guide/how/flow-graph.md`;
  - `docs/reference/cli.md`;
  - the security index;
  - the `changed` fragment.
