# Design

## Context

This design fits these code facts (develop at c48af28e):
- **The definition.** `flowdef.TICKET` is a `Level` of 13 nodes and 24 edges. An edge has `frm`, `to`, `label`, a text `condition`, `guards`, `moves` and an optional `bound` id. `BOUNDS` maps `attempts`, `review-rounds`, `replans` and `sendbacks` to `general.max_attempts`, `general.max_review_rounds`, `general.max_replans` and `general.max_sendbacks` (defaults 2, 2, 1, 3). `flowdef` imports `hooks` and `config`, so it is a legacy module.
- **The code's transitions.** No single place moves a ticket. The work path is `loop.next_ticket`/`pick_ticket` (selection), `gitops.ticket_worktree` (dispatch), `kinds._process_work` (agent result, post-run checks, attempt gate, review request via `set_pending_review` and `create_child`), `kinds._fail` and `kinds.escalate` (retry, replan, `needs-human`) and `gitops.finish_closed_replans`. The review path is `kinds._process_review` and `loop._recover_review`. Approval and merge go through `gitops.hold_for_approval`, `gitops.merge_or_hold`, `cli.cmd_approve`, `gitops.send_back` and `app.merge.finish_ticket` (the merge service, ADR-0133).
- **The records.** `TicketRecord` and `ReviewRecord` (ADR-0124) hold `attempts`, `review_rounds`, `sendbacks` and `replans`, but no state-machine state. `ReviewRecord.review_of` names the reviewed ticket.
- **Events.** Only pipeline runs publish `UnitTransitioned` (REQ-600). Ticket merges publish `UnitMerged` and `UnitClosed` through the merge service.
- **The journal.** `journal.append` writes one JSON line under the state lock and never raises; `read` skips lines whose `type` is not in `_TYPES`. `[general] journal = false` turns it off.
- **`orch flow show`** (`cli.cmd_flow_show`) reads `orch.toml` only and is registered with the feature `flow-graph` (commands `flow`, `graph`) in `graph.py`.

Security contracts touched: none. The shadow reads no ticket text and no agent output. Outcomes and node ids are fixed names in the code; a unit key is a Beads id that the journal line cuts like other ids.

## Goals / Non-Goals

Goals:
- The ticket-level state machine of `flowdef` runs as code, beside the real flow, on every real ticket and review transition.
- Every difference is visible: a rate-limited log line, a journal line and `orch flow drift`.
- Feature parity: the flow does exactly what it does today, also when the engine is wrong or raises.

Non-goals:
- The engine deciding anything (F2).
- The change and pipeline levels (F3).
- Fixing a drift in this change.

## Decisions

### Decision 1: A pure engine fed with the definition as data

`core/flow.py` holds the types: `FlowMachine` (level name, edges as `(frm, to, label, bound)` and the bound values), `Observation` (unit, `before`, `outcome`, `after`, counters, flags), `Drift` (unit, `kind`, `before`, `outcome`, `actual`, `expected`) and `DriftKind`. `services/flowengine.py` holds `FlowEngine(machine)` with `expect(observation) -> Expectation` (the expected edge, or the reason none fits). Neither imports `flowdef`: the service layer may not import a legacy module (ADR-0119 Decision 6). `app/flowshadow.py` builds the machine once per `orch run` start from `flowdef.TICKET`, `flowdef.BOUNDS` and the configured bound values, the same values `orch flow show` prints.

Rejected:
- **The engine reads `flowdef` directly.** It breaks the layer rule, and moving `flowdef` into `core` would move a module with its callers and tests, which is not this step.
- **The engine as a method of `flowdef`.** That puts runtime logic into the descriptive module that REQ-399 keeps free of it, and F2 would have to move it again.

### Decision 2: One rule per edge, keyed by the edge id

The engine's rule table maps each ticket-level edge id (`<from>><to>:<label>`, the id of the orch-flow document) to one outcome and one condition. The outcome names what happened, never where to go. The condition is a pure function of the counters, the bounds and the flags `review-role` (a review role applies), `human-needed` (the approval rules ask for a human), `integration` (the ticket merges into an integration branch) and `env-failure` (the gate failure was an environment fault). The engine takes the edges out of `before` whose outcome matches and whose condition holds: exactly one gives the expected node; none or more than one give `no-rule`.

| Edge | Outcome | Condition |
|---|---|---|
| `start>dispatch:ready` | `selected` | always |
| `dispatch>implement:dispatched` | `dispatched` | always |
| `implement>post-run-checks:done` | `agent-done` | always |
| `post-run-checks>attempt-gate:checked` | `checks-passed` | always |
| `post-run-checks>implement:base conflict` | `base-conflict` | `sendbacks < max_sendbacks` |
| `attempt-gate>implement:red` | `gate-red` | not `env-failure` and `attempts < max_attempts` |
| `attempt-gate>replan:attempts used up` | `gate-red` | not `env-failure`, attempts used up, `replans < max_replans` |
| `attempt-gate>needs-human:replans used up or env failure` | `gate-red` | `env-failure`, or attempts and replans used up |
| `attempt-gate>review:green` | `gate-green` | `review-role` |
| `attempt-gate>approval:no review_role` | `gate-green` | not `review-role` |
| `replan>closed:sub-tickets carry the work` | `replan-done` | always |
| `review>implement:changes_requested` | `changes-requested` | `review_rounds < max_review_rounds` |
| `review>implement:base conflict` | `base-conflict` | `sendbacks < max_sendbacks` |
| `review>needs-human:rounds used up` | `changes-requested` | `review_rounds >= max_review_rounds` |
| `review>approval:approved` | `approved` | always |
| `approval>merge:no human needed` | `approval-decided` | not `human-needed` |
| `approval>human-approval:human needed` | `approval-decided` | `human-needed` |
| `human-approval>merge:orch approve` | `human-approved` | always |
| `merge>implement:send-back` | `merge-failed` | `sendbacks < max_sendbacks` |
| `merge>needs-human:send-backs used up` | `merge-failed` | `sendbacks >= max_sendbacks` |
| `merge>merged:into base` | `merged` | not `integration` |
| `merge>merged:into integration branch` | `merged` | `integration` |
| `needs-human>dispatch:label removed` | `selected` | always |
| `needs-human>closed:closed` | `closed` | always |

The counters are the record's values before the code's own increment of this transition; each observation site passes them so. A unit test checks that the rule table and `flowdef.TICKET` have the same edge ids, so a new or renamed edge fails the gate until it gets a rule.

Rejected:
- **Using the edge label as the outcome.** Labels such as `attempts used up` already state the decision, so the engine would only echo the code.
- **Adding an `outcome` field to `flowdef.Edge`.** It changes the orch-flow JSON document that `orch flow show --format json` prints and orch-ui reads; this step keeps that output unchanged (migration rule 2).

### Decision 3: Observation sites call `observe` after the code acted

`app/flowshadow.observe(db, unit, before, outcome, after, *, record, flags)` is called once per transition, after the code has made it (label set, status changed, record saved). It returns `None`. Its body runs inside one `try` that catches `Exception`, logs `flow shadow: <ExceptionType>` once per type and process, and returns. So a wrong rule, a missing value or a bug in the shadow cannot change what the code does next (REQ-649).

`app/flowshadow.OBSERVED` maps every ticket-level edge id to its observation site (a code reference such as `kinds._process_work`) or to `None` with the reason `human` for an edge a human makes outside orch (`needs-human>closed:closed`). A unit test checks that `OBSERVED` and `flowdef.TICKET` have the same edge ids and that every code reference resolves, like `flowdef.drift()` does for node references.

| Site | Edges observed |
|---|---|
| `loop.pick_ticket` (or the place in `loop` that starts the chosen ticket) | `start>dispatch`, `needs-human>dispatch` |
| `gitops.ticket_worktree` caller in the dispatch | `dispatch>implement` |
| `kinds._process_work` | `implement>post-run-checks`, `post-run-checks>attempt-gate`, `attempt-gate>implement`, `attempt-gate>review`, `attempt-gate>approval` |
| `kinds._fail`, `kinds.escalate` | `attempt-gate>replan`, `attempt-gate>needs-human`, `review>needs-human` |
| `gitops.finish_closed_replans` | `replan>closed` |
| `kinds._process_review` | `review>implement:changes_requested`, `review>approval` |
| `gitops.send_back` | the three `base conflict`/`send-back` edges and `merge>needs-human` |
| `gitops.hold_for_approval`, `gitops.merge_or_hold` | `approval>merge`, `approval>human-approval` |
| `cli.cmd_approve` | `human-approval>merge` |
| `app.merge.finish_ticket` | the two `merge>merged` edges |

The task that adds a call may name a nearby function of the same module instead, when that is where the code's action completes; it updates `OBSERVED` to match.

Rejected:
- **Inferring transitions by classifying each ticket every pass** (as `graph.step_of` does from labels and status). It sees only the node, not the outcome, so the engine could not compute its own transition; it misses transitions that start and end within one pass; and it reads every open ticket every pass.
- **Publishing `UnitTransitioned` for tickets and shadowing in a subscriber.** The events of a ticket would then be published by the old path, and F2 would have to move them again. Subscribers also run after the outbox delivery, so a subscriber could not see the counters before the increment.
- **Calling the engine before the code decides and comparing afterwards.** It needs the call to wrap each decision, which changes the call sites more than one line after the action, and invites using the engine's answer.

### Decision 4: Review units on the review node

A review unit has no level of its own in `flowdef`. The shadow treats it as standing at the ticket-level node `review` for its whole life:
- **Created.** Where the code creates a review ticket (`kinds._process_work` after `create_child`, and `loop._recover_review` when it adopts one), it observes `start → review` with the outcome `review-requested` for the review unit (`review:<db>:<id>`). The shadow checks that the reviewed ticket's last seen node is `review`; otherwise it reports `out-of-step` for the review unit.
- **Verdict.** `kinds._process_review` observes the review unit's edge out of `review` (outcomes `approved` and `changes-requested`, with the reviewed ticket's counters), and the same edge for the reviewed ticket. The review unit is then forgotten.

Rejected:
- **A new `review` level in `flowdef`.** `orch flow show` would print four levels, which REQ-399 and REQ-401 ("three levels") rule out without a behaviour change this candidate does not ask for.
- **Shadowing only the ticket.** The candidate names Review units, and a review created for a ticket that is not at `review` (for example a duplicate after recovery) would stay unseen.

### Decision 5: Four drift kinds and an in-memory last-seen node

For each observation the shadow reports:
- `no-edge`: the definition has no edge from `before` to `after`;
- `out-of-step`: the shadow saw the unit last at another node than `before`;
- `no-rule`: no rule, or more than one rule, fits `before` and the outcome;
- `other-target`: one rule fits and its edge leads to another node than `after`.

`no-edge` and `other-target` are exclusive: an observation with no edge to `after` reports `no-edge`, and also `other-target` only when a rule picks a node. The shadow then remembers `after` (the code's choice) for the unit, so one drift does not cause a drift at every later step. It forgets a unit that reaches an end node (`merged`, `closed`). An observation `start → dispatch` for a unit last seen at `needs-human` is the edge `needs-human>dispatch`: the human removed the label outside orch.

The memory lives in the process only. After a restart, the first observation of each unit has no last-seen node and cannot report `out-of-step`.

Rejected:
- **Storing the last node in `state.json` or in the ticket record.** It adds a state field this step does not need, and F2 adds the real state to the record.
- **Remembering the engine's node instead of the code's.** One drift would then repeat at every later transition of the unit.

### Decision 6: Journal every drift, rate-limit the log

Each drift is one journal line `{"type": "flow-drift", "at", "repo", "unit", "level": "ticket", "kind", "from", "outcome", "to", "expected"}` written by `journal.append_flow_drift`. `expected` is a node id or `null`. All values except `repo` and `unit` are fixed names from the code; `repo` and `unit` are cut like the other journal ids. With `[general] journal = false` the shadow writes no line and only logs.

The log line is `flow drift: <kind> <unit> <from> --<outcome>--> <to> (flowdef: <expected or none>)`. It is written once per signature (`kind`, unit kind, `from`, `outcome`, `to`, `expected`) per dispatcher process. After 20 signatures, one line `flow drift: more signatures, see orch flow drift` is written once and no further drift lines.

Rejected:
- **A time window for the log** (once per signature per hour). It needs a clock in the rule and still repeats a systematic drift forever in a long run; the count-based limit is enough and testable without time.
- **Journaling only the first occurrence of a signature.** `orch flow drift` then could not count how often a drift happens or name the last unit.

### Decision 7: `orch flow drift` reads the journal only

`orch flow drift [--repo DB] [--format text|json]` reads the `flow-drift` journal lines, keeps those of the repo (all repos without `--repo`), and groups them by signature. Text: one line per signature, the most frequent first: count, kind, unit kind, `from --outcome--> to`, `flowdef: expected`, the last unit and the last time. With no line it prints `flow drift: no drift recorded` and exits 0; with lines it exits 1, so a script can check it; an unknown repo exits 2. JSON: `{"schema": "orch-flow-drift", "v": 1, "drifts": [...]}` with the same fields. With the journal off it says so and exits 0. Like `orch flow show`, it takes no lock, reads no state, starts no process and calls no `bd`; it escapes every printed value with `one_line`.

The feature `flow-shadow` (`default_on=True`, no keys, docs `docs/guide/how/flow-shadow.md, docs/reference/cli.md`) is registered in `app/flowshadow.py`; the top-level command `flow` stays registered by `flow-graph`. `beads_orch.app.flowshadow` joins `hooks.BUILTIN_FEATURE_MODULES` (ADR-0095 Decision 5, project decision of 2026-11-05).

Rejected:
- **Printing drift in `orch status`.** Drift concerns the definition, not the work in flight; status stays as it is.
- **Including `flowdef.drift()` in the report.** The static check runs in the test suite; mixing both kinds in one report hides which one changed.

### Decision 8: No old path is removed in this step

The shadow computes beside the code and decides nothing, so there are no two live implementations of one behaviour (migration rule 1). The code that makes the transitions is the old path that F2 removes when the engine drives; F2 removes the shadow with it. `flowdef.drift()` stays (ADR-0119 "Consequences").

Rejected:
- **Letting the engine own the bound checks now** (for example `attempts < max_attempts` in `kinds`). The engine would then decide, which is F2's step and needs F1's evidence first.

## Invariants

- **No push, branch move or merge** is added; merges still go only through `adapters.git.GitVcs.merge_into`.
- **Hooks never stop the loop** is untouched: no hook event is added. The shadow keeps the same guarantee for itself (Decision 3).
- **Agent output is untrusted:** outcomes are fixed names chosen by the code from its own decisions, never text from a result file or a ticket.
- **No new runtime dependency**; `core` and `services` stay standard library only and import no legacy module.
- **Compatibility:** no `orch.toml` key, state field or result-file field changes. Journal readers skip unknown types, so an older orch reading a journal with `flow-drift` lines ignores them.

## Risks / Trade-offs

- **Noise from a wrong rule.** A rule the definition does not express well yields a drift at every ticket. The log limit (Decision 6) keeps the log readable; the journal grows by at most one line per transition (about ten per ticket).
- **A missed observation site** shows up as `out-of-step` at the next site, not as silence. The `OBSERVED` test makes a missing site for a whole edge fail the gate.
- **Call-site churn.** About 15 one-line calls go into legacy modules that F2 rewrites. They are marked with a comment naming F2.

## Migration

Nothing to migrate. Old journals have no `flow-drift` lines, and `orch flow drift` reports none. F2 (`beads-orch-r28a`) replaces the observation calls by engine-driven transitions, removes `app/flowshadow.py` and moves the review shadow into the Review state machine.
