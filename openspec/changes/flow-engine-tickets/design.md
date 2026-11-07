# Design

## Context

This design fits these code facts (develop at `344dbc62`, 2026-11-07):
- **The shadow (F1, ADR-0139).**
  - `services/flowengine.FlowEngine.expect` holds one rule (outcome and condition) per ticket-level edge and decides nothing.
  - `app/flowshadow.observe` is called at 21 sites after the code has acted. It keeps the last node per unit in memory and journals `flow-drift` lines.
  - `OBSERVED` maps each edge to its site.
  - `orch flow drift` groups the journal lines (feature `flow-shadow`).
- **The decisions in the code.**
  - Retry, replan or hold after a red attempt: `kinds._fail` and `kinds.escalate`.
  - Review rounds and the review unit's own attempts: `kinds._process_review`.
  - Send-backs: `gitops.send_back`.
  - The approval decision: `gitops.hold_for_approval` and `gitops.merge_or_hold`.
  - Labels and Beads status are set inline at each of these places.
  - `escalate` follows `escalate_to`. A role of kind `replan` leads to a replan while `replans < max_replans`. Any other role takes the ticket over with `attempts` and `review_rounds` reset. Without `escalate_to`, the ticket stops for a human, through question triage when the role has `needs_human_triage`.
- **The bound arithmetic.**
  - Attempts: `attempts += 1`, then retry while `attempts < max_attempts`.
  - Review rounds: `review_rounds += 1`, then escalate when `review_rounds > max_review_rounds`.
  - Send-backs: check `sendbacks >= max_sendbacks` first, then `sendbacks += 1`.
  - Review attempts: `attempts += 1`, then hold when `attempts >= max_attempts`.
- **The records.** `TicketRecord` and `ReviewRecord` (ADR-0124) hold the four counters and `ReviewRecord.review_of`, but no state. `store/tickets.py` saves them in `state.json` with `version` and `schema`, and keeps unknown keys in `extra`.
- **Events.** `UnitTransitioned` exists. Only pipeline and release runs publish it (REQ-600), and the subscribers `notifications`, `journal` and `follow-up` act only on those unit kinds (`app/reactions.py`). The outbox is pruned.
- **The definition.** `flowdef.TICKET` has 13 nodes and 24 edges. `flowdef.validate` requires every cycle to pass a bounded edge or a node with actor `human`. `flowdef.drift()` resolves every node's and bound's code reference and looks for each bound key as a quoted string in the referenced module's source.
- **Neighbours in flight.**
  - B3 (`merge-service-rest`) replaces `app.merge.finish_ticket` and adds a persisted merge step with one recovery.
  - E2 (`read-model-graph`) moves the step classification of `orch graph` into `services/flowview.py`.
  - Both come before F2 in the pinned order.

Security contracts touched: none new. Outcomes and flags are fixed names in the code. Ticket and agent text never chooses an edge (design Decision 2), and `orch flow drift` keeps its escaping.

## Goals / Non-Goals

Goals:
- Every ticket and review state change is a transition the engine picks from `flowdef`. The code reports what happened, and the engine decides where the unit goes.
- One description of the ticket and review flow. `orch flow show`, the BPMN and `orch graph` draw the machine that runs.
- Feature parity: the same tickets take the same steps, labels, Beads status, counters, notifications and merges as today. The one exception is a cyclic `escalate_to` chain (Decision 4).
- The old path is removed: the observation calls, the shadow, the bound checks in `kinds` and `gitops`, and the ticket parts of `flowdef.drift()`.

Non-goals:
- The change and pipeline levels and the role kinds other than `work` and `review` (F3 and their own units).
- Selection order, admission, the merge queue and question routing.
- A new `orch.toml` key, label or hook event.

## Decisions

### Decision 1: The record stores its node

`TicketRecord.node` and `ReviewRecord.node` (a node id of the ticket or review level, stored as `node` in the record's `state.json` entry) are the unit's state. `to_unit()` returns it as the `UnitRecord` state. `TicketRecord` also gets the counter `escalations` (Decision 4).

A record stored without `node` gets one derived once when it is read:
- `needs-human` label: `needs-human`;
- `ready-to-merge` label: `human-approval` when a stored approval decision says a human must approve, otherwise `merge`;
- `awaiting-review` label or a pending review: `review`;
- `in_progress`: `implement`;
- any other open ticket: `start`;
- a review record: `start`.

The derived node is written with the record's next save. An older orch keeps `node` as an unknown key.

Rejected:
- **Deriving the node from labels at every pass**, as the shadow did with its memory. Two passes can disagree, a restart forgets where the unit was, and the engine could not refuse a transition from the wrong node.
- **A separate `state.json` section for flow states.** It splits one unit's state over two places, which the record versioning of ADR-0124 is meant to avoid.

### Decision 2: `fire` picks the edge and changes the counters; the code only reports

`services/flowengine.FlowEngine.fire(state, outcome, flags) -> Transition | Refusal` is pure.
- `state` is a `FlowState(level, node, counters)`.
- Each rule of the table has three parts: the outcome, the condition, and the counter changes of its edge.
- Exactly one fitting edge gives a `Transition(edge, after, counters)`. No fitting edge, or more than one, gives a `Refusal(reason)`.
- The engine checks the bounds with today's arithmetic (Context):
  - a red attempt counts, then retry while `attempts < max_attempts`;
  - a review round counts, then another round while `review_rounds <= max_review_rounds`;
  - a send-back is checked against `sendbacks < max_sendbacks`, then counts.

The flags are `review-role`, `human-needed`, `integration`, `env-failure` (from F1) and the new `escalate-role` and `escalate-replan`. The code sets each flag from its own configuration and checks, never from ticket or agent text: `escalate_to` names a role of kind other than `replan`, or of kind `replan`.

`app/ticketflow.fire(db, unit, outcome, *, flags=(), work=None)` reads the record (or the `kinds._work` working copy), calls the engine and runs the edge's effects (Decision 3). It then saves the record with the new node and counters, and publishes `UnitTransitioned(before, after)` with the saved version. It returns the transition, so the caller can go on (for example, from `approval` to the merge queue).

Rejected:
- **Keeping the bound checks in `kinds` and `gitops` and letting the engine only check them.** That is the shadow, with two places deciding. The candidate asks the engine to drive.
- **A counter field on `flowdef.Edge`.** It would add a key to every edge of the `orch-flow` document for what is an engine rule. Outcomes and conditions already live in the rule table (ADR-0139 Decision 2).
- **Unifying the bound arithmetic** (for example, checking every bound before counting). It changes how many attempts or send-backs a ticket gets, which breaks parity.

### Decision 3: Effects per edge, run before the save

`app/ticketflow.EFFECTS` maps every edge id of the ticket and review levels to one effect function, or to the explicit `NONE`. The functions are today's code, moved out of the decision sites:
- `kinds`: request a review (`set_pending_review`, `create_child`, `link_review`, label `awaiting-review`);
- `kinds`: back to the implementer (findings, history, status `open`), and an escalation (`set_role`, which the engine's counter reset goes with);
- `kinds`: the stop (`_stop_human`, with question triage);
- `gitops`: the merge queue (label `ready-to-merge`, a human-approval notification);
- `gitops`: send back (`sent_back`, label removed);
- `gitops`: close without review (the `no change` close and its `UnitClosed`).

Legacy modules register their effects when they are imported. `app/ticketflow` imports none of them, which avoids an import cycle. A unit test checks that `EFFECTS` and the two levels have the same edge ids, and that every registered function resolves. This replaces `OBSERVED` and the ticket part of `flowdef.drift()`.

The order is: decide, run the effects, then save and publish. If an effect raises, the record keeps its old node, and the exception takes today's path (the loop's `dispatcher error` hold). So a crash in the middle leaves the unit where the code would have left it today. Effects are idempotent (label add and remove, status set, `create_child` with its key), so running them again on the next pass is harmless.

`orch approve` runs outside the dispatcher, so it fires nothing. It stores the approval and releases a `needs-human` hold as today. The merge queue fires `human-approved` for a unit at `human-approval` when it finds the stored approval, before it merges. So only the dispatcher writes node changes and publishes their events.

The labels `awaiting-review`, `ready-to-merge` and `needs-human` are added or removed for a ticket only by effects and by the holds of Decision 5. A unit test scans `kinds.py`, `gitops.py`, `loop.py`, `cli.py` and `app/merge.py` for these labels outside the registered effects and the hold functions.

Rejected:
- **Save first, then the effects.** If an effect fails, the record names a node whose labels and review ticket do not exist. Recovery would need a stored "effect pending" marker.
- **Effects per target node.** Entering `implement` after a red gate, a review, a send-back or an escalation needs different work.
- **The engine calling effects.** The service layer may not import legacy code (ADR-0119 Decision 6).

### Decision 4: The definition covers every transition the code makes

`flowdef.TICKET` gets these edges, each with its outcome and rule:

| Edge | Outcome | Condition, counters |
|---|---|---|
| `implement>attempt-gate:failed` | `agent-failed` | always: the run failed or returned no `done` result |
| `post-run-checks>attempt-gate:failed` | `checks-failed` | always: invalid decision, unresolved base merge, no change after a send-back |
| `implement>needs-human:cannot run` | `cannot-run` | always: environment or tool failure of the run, prompt core over budget (REQ-528) |
| `implement>replan:questions routed` | `questions-routed` | always: question routing (ADR-0136) chose the replan |
| `attempt-gate>closed:no change` | `no-change` | always: the green branch changes nothing over its base |
| `attempt-gate>implement:escalated` | `gate-red` | attempts used up, `escalate-role`, `escalations < max_escalations`; resets `attempts` and `review_rounds`, counts `escalations` |
| `review>implement:escalated` | `changes-requested` | rounds used up, `escalate-role`, `escalations < max_escalations`; same counters |
| `review>replan:rounds used up` | `changes-requested` | rounds used up, `escalate-replan`, `replans < max_replans` |

After a failed attempt (`agent-failed`, `checks-failed`), the caller fires `gate-red` from `attempt-gate`. So every failed attempt is counted and decided in one place. This covers the second case of bug `beads-orch-hudns`.

These existing rules gain a condition:
- `attempt-gate>replan` needs `escalate-replan`;
- `attempt-gate>needs-human` holds for `env-failure`, or when the attempts are used up and no escalation applies;
- `review>needs-human` holds when the rounds are used up and no escalation applies.

The new bound `escalations` has no `orch.toml` key. Its value is the number of configured roles. It bounds the two `escalated` edges, so `flowdef.validate` accepts their cycles. An acyclic `escalate_to` chain is shorter than the number of roles, so it behaves as today. A cyclic chain, which today escalates without end, stops at `needs-human` after that many escalations. This is the one behaviour difference, and the ADR and the fragment name it.

**Some work ends without an outcome.** The unit then stays at its node, and the loop runs the node's work again when it picks the unit:
- no tool was chosen, no worktree or claim was possible, or the provider is unavailable;
- an answer or a defect fix is awaited;
- a run was interrupted and recovered at startup;
- the merge target is red.

The loop fires `selected` only for a unit at `start` or `needs-human`. A pick of a unit at `dispatch` or `implement` continues that node's work, which covers the first case of `beads-orch-hudns`. `orch flow show` lists these stays in each node's label text.

The first task builds an inventory of every place in `kinds.py`, `gitops.py`, `loop.py`, `cli.py` and `app/merge.py` that changes a ticket's label, status, role or counter. It maps each place to an edge, a stay or a hold, and writes the table into the ADR. A place that fits none of these adds an edge with a rule, a test and a line in the ADR. Each drift ticket that the F1 Workflow follow-up files before that task starts is checked against the table.

Rejected:
- **Turning the retry loops back to `dispatch`** (`attempt-gate>dispatch:red`). It renames four bounded edges, breaks the BPMN layout scenario of REQ-406 and REQ-402's bound scenario, and the worktree and claim checks are already the implement node's work.
- **A `waiting` node.** Every wait is a pause in a node's own work, not a step of the flow. The node would only add unbounded cycles that `validate` must excuse.
- **No bound on escalations.** `validate` would reject the cycle, and keeping today's endless escalation would need a validation exception.

### Decision 5: Refused transitions and holds keep the node

When `fire` gets a `Refusal`:
- the unit stays at its node;
- it is held with `gitops.hold_human` and the reason `flow: no edge for <outcome> at <node>`;
- one `flow-drift` journal line is written with `kind` `no-rule`, `from` the node, `outcome`, `to` the node and `expected` `null`;
- one log line `flow refused: ...` is written per signature per process, with the limit of 20 signatures from ADR-0139 Decision 6.

The other holds are not transitions either, so they also keep the node: `dispatcher error`, `install changed`, `no processor for kind`, and the tester's defect. When the human removes the label, the next pick runs the node's work again.

`orch flow drift` keeps its command, options, output, JSON schema and exit codes (REQ-652). It now reports refusals and still groups older shadow lines of the other kinds. The rate-limited log and the report move from `app/flowshadow.py` to `app/ticketflow.py`.

Rejected:
- **Guessing the most likely edge.** A wrong guess moves a branch or skips a review.
- **A `<node>>needs-human:refused` edge for every node.** It doubles the edges in the BPMN for a case that is a bug.
- **Raising and letting the loop's error path hold the ticket.** The reason would be `dispatcher error, see log`, and no journal line would name the transition.

### Decision 6: Review units run the `review` level

A new level `review` is the sub-level of the ticket node `review`, as `ticket` is of the change node `tickets`. It has these nodes:
- `start`;
- `run` (task, agent);
- `needs-human` (wait, human);
- the ends `approved`, `changes-requested` and `closed`.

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

When a review unit reaches `approved`, `changes-requested` or `closed` through `base-conflict`, `app/ticketflow` fires the matching outcome for the reviewed ticket (`approved`, `changes-requested`, `base-conflict`). The ticket's counters then decide its edge. The review unit's reference is `review:<db>:<rid>`, the review ticket's own id, because it now has its own record and node. `loop._recover_review` adopts a review unit at `start`.

`orch flow show` prints four levels in the order pipeline, change, ticket, review. `docs/architecture.md` gets the generated `review` block (REQ-408 unchanged).

Rejected:
- **Keeping review units at the ticket node `review`** (ADR-0139 Decision 4). The review's own attempts and holds would stay decided in `kinds`, so Review would not be engine-driven.
- **A review level that is not shown.** The candidate asks that `orch flow show` and the BPMN come from the definition that runs.

### Decision 7: Status views read the stored node

E2's `services/flowview.step_of` returns `<level>:<node>` from the record for a ticket or review unit that has one. A ticket record gives `ticket:<node>`, a review record gives `review:<node>`. Rows without a record keep E2's label rules: tickets never dispatched, tickets closed by a human, and rows of other kinds. E2's split of `ready-to-merge` into `approval`, `human-approval` and `merge` (REQ-660) remains the fallback for rows without a record. The instance kinds of REQ-403 are unchanged. A review instance's step is now a node of the `review` level.

Rejected:
- **Keeping the label rules for every row.** The graph would draw a classification beside the machine that runs, which the candidate removes.

### Decision 8: The old path goes in this change

Removed:
- `app/flowshadow.py`: `observe`, `OBSERVED`, the last-seen memory and `machine()`, which moves to `app/ticketflow.py`;
- the 21 observation calls, `kinds._counts`, `kinds._observe_verdict` and `kinds._observe_unit`, `gitops._observe_send_back` and `app.merge._observe_merged`;
- the six bound checks named in the proposal;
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

## Invariants

- **No push, branch move or merge** is added. Merges still go only through `adapters.git.GitVcs.merge_into`, inside the merge service. The engine runs no git command.
- **Hooks never stop the loop** is untouched: no hook event is added. `UnitTransitioned` for tickets and reviews goes through the outbox, whose subscribers ignore these unit kinds today. A test pins this.
- **Agent output is untrusted:** the outcome is chosen by orch's code from the result's known `status` values and its own checks. No result or ticket text becomes an outcome, a flag or a node.
- **Layers:** `core/flow.py` and `services/flowengine.py` stay standard library only. `app/ticketflow.py` is the composition root and imports no effect module.
- **Compatibility:** no `orch.toml` key changes. `state.json` gains `node` and `escalations` in ticket entries and `node` in review entries. Older records get a node derived on read (Decision 1). The `orch-flow` document keeps `"v": 1` and gains values only.

## Risks / Trade-offs

- **A missed transition holds a ticket.** If the inventory misses a place, the engine refuses there and holds the ticket for a human. That is visible and safe, but it stops work. The e2e flows of the test suite run every path the existing tests know, and the bound parity test runs each bound at several values.
- **Derived nodes after the upgrade.** A ticket mid-flight at the upgrade gets its node from its labels. A ticket whose labels disagree with its real step is refused at its next transition and held, rather than guessed.
- **More outbox entries.** About ten `UnitTransitioned` per ticket. They are pruned like the others, and the follow-up watches the `state.json` size and the pass time.
- **Call-site churn in legacy modules.** The decision sites shrink to "report an outcome", and their effects move into named functions. The tests of `kinds` and `gitops` keep their assertions.

## Migration

- A record without `node` gets one derived on read and stored with its next write (Decision 1). No other migration is needed, and no `orch.toml` change.
- Journals keep their `flow-drift` lines from the shadow, and `orch flow drift` still reports them.
- F3 (`beads-orch-j1ot`) takes the change level and drops the remaining parts of `flowdef.drift()`.
